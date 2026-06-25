# Posit Integration in Clarinet

## Overview

Clarinet is a parameterizable RISC-V processor that extends the
[Flute](https://github.com/bluespec/Flute) pipeline with support for posit
arithmetic.  The posit arithmetic unit (PAU) is the open-source
**Melodica** core, developed at the HPC Lab, IIT Bombay.

Both the Melodica core and its integration into the CPU are written in
**Bluespec SystemVerilog (BSV)** and are fully implemented in the current
source tree.  This document describes the architecture, instruction
encodings, pipeline modifications, test methodology, and known limitations.

Academic reference: https://arxiv.org/abs/2006.00364

---

## Table of Contents
1. [Architecture](#architecture)
2. [Instruction Encoding](#instruction-encoding)
3. [Pipeline Modifications](#pipeline-modifications)
4. [Build System](#build-system)
5. [Test Methodology](#test-methodology)
6. [Limitations and Known Issues](#limitations-and-known-issues)

---

## Architecture

### High-Level Block Diagram

```
┌────────────────────────────────────────────────────────────────┐
│                         Clarinet CPU                           │
│                                                                │
│  StageF → StageD → Stage1(EX) → Stage2(MEM/FP) → Stage3(WB)  │
│                         │              │               │       │
│                    GPR/FPR/PPR    FBox_Core       GPR/FPR/PPR │
│                    bypass read    (FPU + PAU)      writeback   │
│                                       │                        │
│                               ┌───────────────┐               │
│                               │  FBox_Core    │               │
│                               │  ┌─────────┐  │               │
│                               │  │  FPU    │  │ (IEEE F/D)    │
│                               │  └─────────┘  │               │
│                               │  ┌─────────┐  │               │
│                               │  │ mkPosit │  │ (Posit)       │
│                               │  │  Core   │  │               │
│                               │  └─────────┘  │               │
│                               └───────────────┘               │
└────────────────────────────────────────────────────────────────┘
```

### Posit Register File (PPR)

- File: [`src_Core/RegFiles/PPR_RegFile.bsv`](../src_Core/RegFiles/PPR_RegFile.bsv)
- 32 × `PositWidth`-bit registers (where `PositWidth` is 8, 16, 24, or 32)
- Unlike GPR, posit register 0 is **not** hardwired to zero — all 32 registers are writable
- Reset initializes all registers to 0

### Melodica (PositCore) Internal Structure

File: [`Melodica/src_bsv/PositCore.bsv`](../Melodica/src_bsv/PositCore.bsv)

```
Request (Posit_Req) → ffI FIFO
                         │
              ┌──────────▼──────────┐
              │   Extraction Phase   │   Stage 1: decode posit fields
              │  Extracter × 2       │   (regime, exponent, fraction)
              └──────────┬──────────┘
                         │
              ┌──────────▼──────────┐
              │   Compute Phase      │   Stage 2:
              │  Multiplier / Divider│     FMA/FMS → multiply
              │  FtoP converter      │     FDA/FDS → divide
              │  quire.read_req      │     FCVT.P.S → float→posit
              └──────────┬──────────┘
                         │
              ┌──────────▼──────────┐
              │  Accumulate Phase    │   Stage 3:
              │  quire.accumulate    │     FMA/FMS/FDA/FDS → quire
              │  Normalizer          │     FCVT.P.R → normalise quire
              │  PtoF converter      │     FCVT.S.P → posit→float
              └──────────┬──────────┘
                         │
                    ffO FIFO → Response (Fpu_Rsp)
```

The **Quire** is an internal accumulator (width = PositWidth²/2 bits) that
holds exact intermediate results for fused-accumulate operations.  It is
shared across consecutive FMA/FMS/FDA/FDS instructions and is only read back
via the `FCVT.P.R` (quire→posit) instruction.

### Sub-Module Sources (all in `Melodica/src_bsv/`)

| Directory | Module | Purpose |
|-----------|--------|---------|
| `lib/` | `Extracter` | Decode posit regime/exp/frac |
| `lib/` | `Normalizer_*stage` | Encode posit from internal representation |
| `lib/` | `Posit_User_Types` | All derived type widths |
| `lib/` | `Posit_Numeric_Types.*.bsv` | Basic PositWidth/ExpWidth constants |
| `Multiplier/` | `Multiplier`, `Mul_PNE_PC` | FMA/FMS multiply |
| `Divider/` | `Divider`, `Div_PNE_PC` | FDA/FDS divide |
| `Adder/` | `Adder`, `Add_PNE_PC` | (standalone adder pipeline) |
| `FtoP/` | `FtoP_PNE_PC` | IEEE single → posit |
| `PtoF/` | `PtoF_PNE_PC` | Posit → IEEE single |
| `Fused_Op/` | `Quire` | Quire accumulator register |
| `Mac/` | – | MAC variant sources |

### FBox_Core Posit Dispatch

File: [`src_Core/CPU/FBox_Core.bsv`](../src_Core/CPU/FBox_Core.bsv)

The `FBox_Core` module hosts both the legacy `mkFPU` (IEEE arithmetic) and
`mkPositCore` (posit arithmetic).  When a posit instruction is dispatched
(under `\`ifdef POSIT`), the `FBox_Core` state machine:

1. Sets `stateR <= FBOX_REQ` with the decoded request
2. Dispatches to `positCore.server_core.request.put(...)` 
3. For quire-updating ops (FMA/FMS/FDA/FDS, FCVT.R.P): immediately generates
   a **dummy pipeline response** (nanboxed zero) so the pipeline continues
4. For result-producing ops (FCVT.S.P, FCVT.P.S, FCVT.P.R, PMV.X.W,
   PMV.W.X): waits for `positCore.server_core.response.get` and returns the
   real value

---

## Instruction Encoding

All posit instructions use the standard RISC-V `op_FP` opcode (`7'b10_10_011`),
consistent with RISC-V F/D floating point instructions.  The `funct7` field
differentiates posit operations from IEEE FP operations.

### Posit Arithmetic Instructions

All arithmetic instructions also use `f2 = 2'b10` in bits `[26:25]` to
distinguish posit from single (`f2=00`) and double (`f2=01`) precision.

| Mnemonic   | `funct7` | `rs2` field | Description |
|------------|----------|-------------|-------------|
| `FMA.P`    | `0x32`   | rs2 = posit source | Fused Multiply-Accumulate: Quire += p1 × p2 |
| `FMS.P`    | `0x36`   | rs2 = posit source | Fused Multiply-Subtract: Quire -= p1 × p2   |
| `FDA.P`    | `0x3A`   | rs2 = posit source | Fused Divide-Accumulate: Quire += p1 ÷ p2   |
| `FDS.P`    | `0x3E`   | rs2 = posit source | Fused Divide-Subtract: Quire -= p1 ÷ p2     |

**Note:** FMA/FMS/FDA/FDS do not write an architectural register (rd is
ignored); the quire is the implicit destination. The pipeline generates a
dummy response immediately.

### Conversion Instructions

| Mnemonic   | `funct7` | `rs2` field | Description |
|------------|----------|-------------|-------------|
| `FCVT.P.S` | `0x26`   | `rs2_S = 5'h00` | IEEE single → Posit (result in PPR[rd]) |
| `FCVT.S.P` | `0x24`   | `rs2_P = 5'h10` | Posit → IEEE single (result in FPR[rd])  |
| `FCVT.P.R` | `0x2A`   | `rs2_R = 5'h11` | Quire → Posit (result in PPR[rd])        |
| `FCVT.R.P` | `0x2A`   | `rs2_P = 5'h10` | Posit → Quire (Quire initialised from p1) |

**Note:** `FCVT.P.R` must not be issued while any FMA/FMS/FDA/FDS operations
are in-flight through the Melodica pipeline (the `rg_inflight` counter guards
this).

### Move Instructions

| Mnemonic   | `funct7` | `rs2` field | Description |
|------------|----------|-------------|-------------|
| `PMV.X.W`  | `0x70`   | `rs2_P = 5'h10` | Move raw PPR bits to GPR (sign-extended) |
| `PMV.W.X`  | `0x7A`   | —               | Move raw GPR bits to PPR                |

### Load / Store Instructions

Posit loads and stores share the `op_LOAD_FP` / `op_STORE_FP` opcodes with
IEEE FP but use a distinct `funct3` value:

| Mnemonic | `funct3` | Description |
|----------|----------|-------------|
| `PLW`    | `3'b110` | Load posit word from memory into PPR[rd] |
| `PSW`    | `3'b110` | Store PPR[rs2] to memory |

The cache treats posit load/store as signed 32-bit word operations (`f3_FLW`)
internally; the CPU sets the funct3 field for the cache request explicitly.

---

## Pipeline Modifications

### Stage 1 (Execute / ALU) — `CPU_Stage1.bsv`, `EX_ALU_functions.bsv`

**Register reads:**
- PPR rs1 and rs2 are read combinatorially from `ppr_regfile`
- Both reads pass through a two-level bypass network (`pbypass_from_stage3`,
  `pbypass_from_stage2`) before being forwarded to the ALU

**Stall condition:**
- Stage 1 asserts `OSTATUS_BUSY` if either posit bypass is pending
  (`prs1_busy || prs2_busy`)

**ALU decode (`fv_FP` function):**
- Posit instructions dispatch the same `OP_Stage2_FD` opcode as IEEE FP
- ALU outputs include:
  - `rd_in_ppr` — result should go to PPR
  - `no_rd_upd` — quire-only op; no architectural writeback
  - `rs_frm_ppr` — store data comes from PPR
  - `pval1`, `pval2` — posit operand values

### Stage 2 (Memory / FBox) — `CPU_Stage2.bsv`, `FBox_Core.bsv`

**Dispatch:**
- `OP_Stage2_FD` operations are forwarded to the FBox
- The FBox request includes `pv1` and `pv2` (posit operands) alongside
  IEEE FP operands `v1`/`v2`/`v3`

**Bypass from Stage 2:**
- `pbypass` is set to `BYPASS_RD` when a PPR load is in progress
  (value not yet available, but register name is known)
- `pbypass` is set to `BYPASS_RD_RDVAL` when the FBox produces a PPR result

**Memory handling:**
- `rs_frm_ppr` → selects `wdata_from_ppr` for stores
- `rd_in_ppr` → result from dcache written to `prd_val` field in
  `Data_Stage2_to_Stage3`

### Stage 3 (Writeback) — `CPU_Stage3.bsv`

**Register writeback priority:**
1. If `rd_in_fpr` → write `frd_val` to FPR (IEEE FP)
2. Else if `rd_in_ppr && !no_rd_upd` → write `prd_val` to PPR (posit result)
3. Else → write `rd_val` to GPR (integer result)

**Bypass from Stage 3:**
- `pbypass.bypass_state = BYPASS_RD_RDVAL` for valid PPR writeback cycles
- `pbypass.bypass_state = BYPASS_RD_NONE` for quire-only ops

### Compilation Flags

| Flag | Source file | Effect |
|------|-------------|--------|
| `POSIT` | All CPU stages | Enables posit register file, bypass, instruction decode |
| `ONLY_POSITS` | CPU.bsv, Stage1–3, FBox_Core | Disables IEEE FPR; PPR is the only FP register file |
| `INCLUDE_PDIV` | FBox_Core, PositCore | Enables FDA.P / FDS.P divide pipeline |

---

## Build System

### Available Build Configurations

Located in `builds/` directory. Build directories follow the naming convention:

```
RV32ACFIMSU_P{width}[_P]_verilator
```

where `{width}` is 8, 16, 24, or 32, and the optional `_P` suffix indicates
`ONLY_POSITS` mode (no IEEE FP register file).

| Directory | PositWidth | ONLY_POSITS | Divider |
|-----------|------------|-------------|---------|
| `RV32ACFIMSU_P32_verilator` | 32 | No | No |
| `RV32ACFIMSU_P32_P_verilator` | 32 | Yes | No |
| `RV32ACFIMSU_FDIV_P32_verilator` | 32 | No | Yes |
| `RV32ACFIMSU_FDIV_P32_P_verilator` | 32 | Yes | Yes |
| (and P8, P16, P24 variants) | … | … | … |

### Key Makefile Variables

```makefile
# In builds/RV32ACFIMSU_P32_verilator/Makefile:
BSC_COMPILATION_FLAGS += \
    -D POSIT                     # Enable posit support

# paths to Melodica BSV sources
CUSTOM_DIRS = \
    ./src_bsv:\                  # build-local Posit_Numeric_Types.bsv
    $(REPO)/Melodica/src_bsv:\
    $(REPO)/Melodica/src_bsv/common:\
    $(REPO)/Melodica/src_bsv/lib:\
    $(REPO)/Melodica/src_bsv/FtoP:\
    $(REPO)/Melodica/src_bsv/Fused_Op:\
    $(REPO)/Melodica/src_bsv/PtoF
```

### Posit_Numeric_Types.bsv

Each build directory contains a pre-generated `src_bsv/Posit_Numeric_Types.bsv`
with width-specific constants (`PositWidth`, `ExpWidth`, `FracWidth`, etc.).

To regenerate for a different posit configuration:
```bash
cd Melodica/src_bsv/lib
./Gen_Posit_Numeric_Types --posit-width 32 --exp-width 2 --float-width 32
```

### Building

Requires the free/open-source [`bsc` compiler](https://github.com/B-Lang-org):

```bash
cd builds/RV32ACFIMSU_P32_verilator
make compile        # BSV → Verilog RTL
make simulator      # Verilog → Verilator simulation executable
make test           # Run rv32ui-p-add
```

---

## Test Methodology

### Posit Smoke Test

A pre-compiled test binary is provided at `Tests/isa/rv32uf-p-posits`.
The assembly source is at `riscv-tests/isa/rv32uf/posits.S`.

The test exercises:

| Instruction | Operation | Expected Result |
|-------------|-----------|-----------------|
| `fma.p` | 2.5 × 4.0 → Quire | Quire = 10.0 (= 20.0 – initial 0) |
| `fms.p` | Quire -= 2.5 × 4.0 | Quire = 0.0 |
| `fda.p` | 1.0 ÷ 4.0 → Quire | Quire = 0.5 |
| `fds.p` | Quire -= 1.0 ÷ 2.0 | Quire = 0.0 |
| Load/Store | PLW/PSW roundtrip | 2.5 preserved |

To run the posit test:
```bash
cd builds/RV32ACFIMSU_P32_verilator
make TEST=rv32uf-p-posits test
```

### Regression Testing

The full RISC-V ISA regression can be run:
```bash
make isa_tests    # Runs all relevant tests for the configured architecture
```

The Python regression script is at `Tests/Run_regression.py`.

### GCC/Binutils for Posit Instructions

Clarinet includes modified binutils that recognise the posit instructions.
See `binutils/` directory for build instructions.  The new instruction
mnemonics are:

```
fma.p   frd, frs1, frs2    # Fused Multiply-Accumulate
fms.p   frd, frs1, frs2    # Fused Multiply-Subtract
fda.p   frd, frs1, frs2    # Fused Divide-Accumulate (BUGGY)
fds.p   frd, frs1, frs2    # Fused Divide-Subtract   (BUGGY)
fcvt.p.s frd, frs1         # Float to Posit
fcvt.s.p frd, frs1         # Posit to Float
fcvt.p.r frd               # Quire to Posit
fcvt.r.p frd, frs1         # Posit to Quire (init)
pmv.x.w  rd,  frs1         # Move posit reg to GPR
pmv.w.x  frd, rs1          # Move GPR to posit reg
flw.p   frd, imm(rs1)      # Load posit (uses PLW encoding)
fsw.p   frs2, imm(rs1)     # Store posit (uses PSW encoding)
```

---

## Limitations and Known Issues

### 1. Divider Pipeline Hangs (CRITICAL)
- **Affected instructions:** `FDA.P` (Fused Divide-Accumulate), `FDS.P`
  (Fused Divide-Subtract)
- **Source:** Comment in `Melodica/src_bsv/PositCore.bsv`, line 29:
  `// Known Problems: 1. DIV pipeline hangs`
- **Status:** The divider is conditionally compiled under `-D INCLUDE_PDIV`
  and is disabled by default
- **Workaround:** Do not use `FDA.P` or `FDS.P` instructions

### 2. Quire Concurrency / Memory Model
- Quire-updating operations (FMA/FMS) complete in the pipeline immediately
  (dummy response), but the actual accumulation happens asynchronously
  inside Melodica
- `FCVT.P.R` (quire readback) is guarded by an inflight counter
  (`rg_inflight`) and will stall until all preceding quire operations have
  actually completed
- Software must not assume the quire value is valid until `FCVT.P.R` is
  executed

### 3. No Tandem Verification for Posit
- The tandem verifier (TV) does not track PPR or Quire state
- Posit loads/stores are explicitly excluded from TV tracing in
  `EX_ALU_functions.bsv` (comment: "Posits are not supported in TV")

### 4. MSTATUS.FS Not Updated for Posit
- IEEE FP updates `MSTATUS.FS` to dirty on FPR writes
- PPR writes do **not** update `MSTATUS.FS`
- If software relies on `MSTATUS.FS` to detect FP state changes, posit
  state changes will be invisible

### 5. Posit Width is Compile-Time Only
- `PositWidth` is a BSV numeric type constant, not a runtime parameter
- Separate RTL must be compiled for each desired posit width (8, 16, 24, 32)

### 6. No bsc Compiler Required for Pre-Generated RTL
- Verilog RTL for all supported configurations is pre-generated in the
  `builds/*/Verilog_RTL/` directories
- The `bsc` compiler is only required if you need to regenerate RTL for
  different configurations

### 7. Posit Test Coverage is Limited
- The included `posits.S` test only covers FMA/FMS/FDA/FDS and PLW/PSW
- No tests for FCVT.P.S, FCVT.S.P, PMV.X.W, PMV.W.X
- No tests for edge cases (overflow to ±MaxPos, NaR handling)

---

## File Reference

### Core CPU Files (modified from Flute baseline)
| File | Posit-related changes |
|------|-----------------------|
| `src_Core/ISA/ISA_Decls.bsv` | WordPL type, f7/rs2 constants, legality/routing functions |
| `src_Core/CPU/CPU_Globals.bsv` | PBypass struct, pval1/pval2 fields in stage data types |
| `src_Core/CPU/EX_ALU_functions.bsv` | Posit ALU decode in fv_FP, fv_LD, fv_ST |
| `src_Core/CPU/CPU_Stage1.bsv` | PPR read, pbypass, pval forwarding to ALU |
| `src_Core/CPU/CPU_Stage2.bsv` | FBox pv1/pv2 dispatch, PPR load/store |
| `src_Core/CPU/CPU_Stage3.bsv` | PPR writeback, pbypass output |
| `src_Core/CPU/CPU.bsv` | PPR instantiation, Stage1–3 pbypass wiring |
| `src_Core/CPU/FBox_Top.bsv` | Added pv1/pv2 to FBox interface |
| `src_Core/CPU/FBox_Core.bsv` | PositCore instantiation, posit dispatch rules |
| `src_Core/RegFiles/PPR_RegFile.bsv` | New file — 32-register posit file |

### Melodica Files (Posit Arithmetic Unit)
| File | Purpose |
|------|---------|
| `Melodica/src_bsv/PositCore.bsv` | Top-level PAU integrating all pipelines |
| `Melodica/src_bsv/PositCore_Coproc.bsv` | Coprocessor variant of PositCore |
| `Melodica/src_bsv/Quire_Adder.bsv` | Quire accumulation helper |
| `Melodica/src_bsv/Scheduler_types.bsv` | Scheduler type definitions |
| `Melodica/src_bsv/lib/Extracter*.bsv` | Posit field extractor (1/4 stage variants) |
| `Melodica/src_bsv/lib/Normalizer*.bsv` | Posit normalizer (1/2/4 stage variants) |
| `Melodica/src_bsv/lib/Posit_User_Types.bsv` | All derived numeric types |
| `Melodica/src_bsv/lib/Posit_Numeric_Types.*.bsv` | Width-specific base constants |
| `Melodica/src_bsv/Multiplier/Multiplier.bsv` | Posit multiplier |
| `Melodica/src_bsv/Divider/Divider.bsv` | Posit divider (known buggy) |
| `Melodica/src_bsv/FtoP/FtoP_PNE_PC.bsv` | Float-to-posit converter |
| `Melodica/src_bsv/PtoF/PtoF_PNE_PC.bsv` | Posit-to-float converter |
| `Melodica/src_bsv/Fused_Op/` | Quire and fused op utilities |
