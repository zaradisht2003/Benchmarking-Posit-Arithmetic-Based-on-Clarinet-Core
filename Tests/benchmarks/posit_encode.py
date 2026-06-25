#!/usr/bin/env python3
"""
posit_encode.py — Generate .word encodings for posit instructions.
Usage: python3 posit_encode.py
Outputs a C header with pre-computed instruction words.
"""

OP_FP = 0x53

def fp_r(f7, rs1, rs2, rm, rd):
    """Encode an R-type FP instruction."""
    return ((f7 & 0x7f) << 25) | ((rs2 & 0x1f) << 20) | \
           ((rs1 & 0x1f) << 15) | ((rm & 0x7) << 12) | \
           ((rd & 0x1f) << 7) | OP_FP

RM_DYN = 7

# Posit f7 values (from ISA_Decls.bsv)
F7_FMA_P    = 0x32
F7_FMS_P    = 0x36
F7_FCVT_P_S = 0x26   # float  -> posit
F7_FCVT_S_P = 0x24   # posit  -> float
F7_FCVT_P_R = 0x2A   # quire  -> posit  (rs2=0x11)
F7_FCVT_R_P = 0x2A   # posit  -> quire  (rs2=0x10, init)
F7_PMV_X_W  = 0x70   # posit reg -> GPR
F7_PMV_W_X  = 0x7A   # GPR -> posit reg

RS2_S       = 0x00   # for FCVT_P_S
RS2_P       = 0x10   # for FCVT_S_P and FCVT_R_P
RS2_R       = 0x11   # for FCVT_P_R

def fma_p(rd, rs1, rs2):
    """FMA.P rd, rs1, rs2  — quire += posit(rs1) * posit(rs2)"""
    return fp_r(F7_FMA_P, rs1, rs2, RM_DYN, rd)

def fms_p(rd, rs1, rs2):
    """FMS.P rd, rs1, rs2  — quire -= posit(rs1) * posit(rs2)"""
    return fp_r(F7_FMS_P, rs1, rs2, RM_DYN, rd)

def fcvt_p_s(rd, rs1):
    """FCVT.P.S rd, rs1  — float -> posit"""
    return fp_r(F7_FCVT_P_S, rs1, RS2_S, RM_DYN, rd)

def fcvt_s_p(rd, rs1):
    """FCVT.S.P rd, rs1  — posit -> float"""
    return fp_r(F7_FCVT_S_P, rs1, RS2_P, RM_DYN, rd)

def fcvt_r_p(rd, rs1):
    """FCVT.R.P rd, rs1  — init quire from posit rs1"""
    return fp_r(F7_FCVT_R_P, rs1, RS2_P, RM_DYN, rd)

def fcvt_p_r(rd, rs1):
    """FCVT.P.R rd, rs1  — quire -> posit into rd"""
    return fp_r(F7_FCVT_P_R, rs1, RS2_R, RM_DYN, rd)

def pmv_x_w(rd_gpr, rs1_fp):
    """PMV.X.W rd, rs1  — posit reg -> GPR"""
    return fp_r(F7_PMV_X_W, rs1_fp, RS2_P, RM_DYN, rd_gpr)

def pmv_w_x(rd_fp, rs1_gpr):
    """PMV.W.X rd, rs1  — GPR -> posit reg"""
    return fp_r(F7_PMV_W_X, rs1_gpr, 0, RM_DYN, rd_fp)

def plw(rd_fp, rs1_gpr, imm12):
    """PLW rd, imm(rs1)  — Load posit word (f3=0b110=6)"""
    # I-type: imm[11:0] | rs1 | f3=110 | rd | op=0000111
    OP_LOAD_FP = 0x07
    F3_PLW = 6
    return ((imm12 & 0xfff) << 20) | ((rs1_gpr & 0x1f) << 15) | \
           (F3_PLW << 12) | ((rd_fp & 0x1f) << 7) | OP_LOAD_FP

def psw(rs2_fp, rs1_gpr, imm12):
    """PSW rs2, imm(rs1)  — Store posit word (f3=0b110=6)"""
    # S-type: imm[11:5] | rs2 | rs1 | f3=110 | imm[4:0] | op=0100111
    OP_STORE_FP = 0x27
    F3_PSW = 6
    imm = imm12 & 0xfff
    return ((imm >> 5) << 25) | ((rs2_fp & 0x1f) << 20) | \
           ((rs1_gpr & 0x1f) << 15) | (F3_PSW << 12) | \
           ((imm & 0x1f) << 7) | OP_STORE_FP

# Verification against known encodings from dump
if __name__ == "__main__":
    checks = [
        (fma_p(0, 3, 4), 0x6441f053, "fma.p ft0, ft3, ft4"),
        (fms_p(0, 3, 4), 0x6c41f053, "fms.p ft0, ft3, ft4"),
        (fcvt_p_s(3, 0), 0x4c0071d3, "fcvt.p.s ft3, ft0"),
        (fcvt_s_p(3, 5), 0x4902f1d3, "fcvt.s.p ft3, ft5"),
        (fcvt_r_p(0, 5), 0x5502f053, "fcvt.r.p ft0, ft5"),
        (fcvt_p_r(5, 0), 0x551072d3, "fcvt.p.r ft5, ft0"),
    ]
    all_ok = True
    for enc, ref, name in checks:
        ok = enc == ref
        print(f"{'OK' if ok else 'FAIL'}: {name} = {enc:#010x} (ref={ref:#010x})")
        all_ok = all_ok and ok
    print(f"\n{'ALL OK' if all_ok else 'SOME FAILED'}")
