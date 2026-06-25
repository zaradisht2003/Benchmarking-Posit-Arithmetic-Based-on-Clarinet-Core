#!/usr/bin/env python3
import os
import subprocess
import sys
import re

def run_command(cmd, cwd=None):
    print(f"Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0:
        print(f"Error running command: {' '.join(cmd)}\n{result.stdout}")
        sys.exit(1)
    return result.stdout

def main():
    benchmarks_dir = os.path.dirname(os.path.abspath(__file__))
    
    # 1. Generate assembly
    gen_script = os.path.join(benchmarks_dir, "gen_benchmarks.py")
    if os.path.exists(gen_script):
        run_command([sys.executable, gen_script], cwd=benchmarks_dir)
    else:
        print("gen_benchmarks.py not found.")
        sys.exit(1)

    # 2. Compile assembly
    # riscv64-unknown-elf-gcc -T bench.ld -nostdlib -nostartfiles -march=rv32imafc -mabi=ilp32f -o bench_ieee_vs_posit.elf bench_ieee_vs_posit.S
    compile_cmd = [
        "riscv64-unknown-elf-gcc", "-T", "bench.ld", "-nostdlib", "-nostartfiles", 
        "-march=rv32imafc", "-mabi=ilp32f", "-o", "bench_ieee_vs_posit.elf", "bench_ieee_vs_posit.S"
    ]
    run_command(compile_cmd, cwd=benchmarks_dir)

    # 3. Convert elf to hex
    elf_to_hex_exe = os.path.join(benchmarks_dir, "..", "elf_to_hex", "elf_to_hex")
    if not os.path.exists(elf_to_hex_exe):
        print(f"elf_to_hex not found at {elf_to_hex_exe}. Try to build it first.")
        sys.exit(1)
    
    hex_cmd = [elf_to_hex_exe, "bench_ieee_vs_posit.elf", "Mem.hex"]
    run_command(hex_cmd, cwd=benchmarks_dir)

    # 4. Run the simulation
    sim_exe = os.path.join(benchmarks_dir, "..", "..", "builds", "RV32ACFIMSU_P32_verilator", "exe_HW_sim")
    if not os.path.exists(sim_exe):
        print(f"Simulator not found at {sim_exe}.")
        sys.exit(1)

    print("Running simulation...")
    sim_cmd = [sim_exe, "+tohost"]
    sim_output = run_command(sim_cmd, cwd=benchmarks_dir)

    # 5. Parse and present the output
    print("\n" + "="*50)
    print("      IEEE vs POSIT BENCHMARK RESULTS")
    print("="*50)
    print(f"{'Benchmark':<25} | {'IEEE Cycles':<15} | {'Posit Cycles':<15}")
    print("-" * 61)

    # Output lines might look like "B1_IEEE_SCALAR_CYCLES: 10618"
    # Because of UART emulation, characters might be duplicated, so we extract the longest lines.
    
    results = {}
    pattern = re.compile(r"^(B\d+)_(IEEE|POSIT)_(.*)_CYCLES:\s*(\d+)")
    
    for line in sim_output.splitlines():
        line = line.strip()
        match = pattern.search(line)
        if match:
            arch = match.group(2) # IEEE or POSIT
            name = match.group(3) # SCALAR, DOT16, etc.
            cycles = int(match.group(4))
            
            if name not in results:
                results[name] = {"IEEE": "N/A", "POSIT": "N/A"}
            
            results[name][arch] = cycles

    # We want a stable order
    order = ["SCALAR", "DOT16", "DOT32", "MATMUL44", "REDUCTION16", "MIXED", "CONV"]
    for name in order:
        if name in results:
            ieee = results[name]["IEEE"]
            posit = results[name]["POSIT"]
            print(f"{name:<25} | {str(ieee):<15} | {str(posit):<15}")
    
    # Print any other found tests
    for name, res in results.items():
        if name not in order:
            print(f"{name:<25} | {str(res['IEEE']):<15} | {str(res['POSIT']):<15}")
    
    print("="*61)

if __name__ == "__main__":
    main()
