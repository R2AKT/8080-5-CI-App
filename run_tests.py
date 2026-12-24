"""Run all unit tests as scripts and collect results."""
import sys
import subprocess
import os

sys.stdout.reconfigure(encoding='utf-8')
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# Set environment for subprocesses
env = os.environ.copy()
env['PYTHONPATH'] = os.getcwd()
env['PYTHONIOENCODING'] = 'utf-8'

# All test files that are standalone scripts (no 'api' dependency)
unit_tests = [
    'tests/test_alu_8080.py',
    'tests/test_emu_integration.py',
    'tests/test_am9511.py', 'tests/test_banked.py', 'tests/test_banked_rom.py',
    'tests/test_cf_ide.py', 'tests/test_ch376s.py', 'tests/test_ch376s_fs.py',
    'tests/test_displays.py', 'tests/test_dma.py', 'tests/test_dma_device.py',
    'tests/test_e1.py', 'tests/test_i16550.py', 'tests/test_i512vi1.py',
    'tests/test_i8251.py', 'tests/test_i8253.py', 'tests/test_i8255.py',
    'tests/test_i8257.py', 'tests/test_i8259.py', 'tests/test_i8272.py',
    'tests/test_i8272_image.py', 'tests/test_i8275.py', 'tests/test_i8276.py',
    'tests/test_i8279.py', 'tests/test_integration_full.py', 'tests/test_interrupts.py',
    'tests/test_librarian_and_linker_resolving.py',
    'tests/test_memory_bus.py', 'tests/test_memory_models.py',
    'tests/test_cpm_boot.py', 'tests/test_quasi_disk.py',
    'tests/test_cpm_full_image.py',
    'tests/test_cpm_interactive.py',
    'tests/test_cpm_unknown_cmd.py', 'tests/test_cpm_dump_ch.py',
    'tests/test_cpm_acceptance.py', 'tests/test_assembler_gaps.py',
    'tests/test_assembler_m80_tdl.py',
    'tests/test_obj_dual_format.py',
    'tests/test_omf80_obj.py',
    'tests/test_cpm_surface.py',
    'tests/test_assembler_vedit_tdl.py',
    'tests/test_assembler_native_fixtures.py',
    'tests/test_system_profiles.py', 'tests/test_config.py',
    'tests/test_port_invert.py', 'tests/test_shadow_rom.py',
    'tests/test_system_integration.py', 'tests/test_wait_cf_ide.py',
    'tests/test_wait_signals.py', 'tests/test_8085.py',
    'tests/test_watch_auto.py',
    'tests/test_hex_tail.py',
    'tests/test_watch_ds.py',
    'tests/test_tape_widget.py',
    # H01-D001: ранее существующие, но незарегистрированные тесты
    'tests/test_alus_imm_verify.py', 'tests/test_asm8080-8085.py',
    'tests/test_asm_for_test.py', 'tests/test_assembler_include.py',
    'tests/test_assembler_linker.py', 'tests/test_bin_compare.py',
    'tests/test_disasm_layout.py', 'tests/test_disasm_range_autoload.py',
    'tests/test_equ_filter.py', 'tests/test_gui_smoke.py',
    'tests/test_invert_port_range.py', 'tests/test_map_autoload.py',
    'tests/test_map_autoload_v2.py', 'tests/test_map_emu_immediate.py',
    'tests/test_mcp_client.py', 'tests/test_ori_equ.py',
    'tests/test_roundtrip_256.py', 'tests/test_set_symbols_check.py',
    'tests/test_system.py',
]

# Split expected vs missing: a missing test file must NOT be a silent skip
expected_tests = list(unit_tests)
unit_tests = [t for t in unit_tests if os.path.isfile(t)]
missing_tests = [t for t in expected_tests if not os.path.isfile(t)]
if missing_tests:
    print(f"WARNING: {len(missing_tests)} expected test file(s) missing:")
    for t in missing_tests:
        print(f"  MISSING: {t}")
    print()
print(f"Running {len(unit_tests)} test scripts...\n")

total_passed = 0
total_failed = 0
total_errors = 0
results = []

for test_file in unit_tests:
    try:
        result = subprocess.run(
            [sys.executable, test_file],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=180, env=env  # 180s: integration tests (CP/M boot+DIR+DUMP+interactive ~90s) fit with margin
        )
        output = result.stdout + result.stderr
        
        # Count ✅ and ❌
        passed = output.count('\u2705')
        failed = output.count('\u2726') + output.count('\u274c')
        
        # Primary signal: non-zero exit code. 'Traceback' marks a crash.
        # NB: the word 'Error' in otherwise successful output is NOT an error by itself.
        has_error = ('Traceback' in output) or (result.returncode != 0)

        status = 'ERROR' if has_error else ('FAIL' if failed > 0 else 'OK')
        results.append((test_file, passed, failed, status, result.returncode))
        total_passed += passed
        total_failed += failed
        if has_error:
            total_errors += 1
        
        # Show non-OK results
        if status != 'OK':
            print(f"  {status}: {test_file} ({passed}✅ {failed}❌)")
            # Show last few lines of error
            lines = output.splitlines()
            for line in lines[-5:]:
                if line.strip():
                    print(f"         {line.strip()[:100]}")
            print()
    
    except subprocess.TimeoutExpired:
        results.append((test_file, 0, 0, 'TIMEOUT', None))
        total_errors += 1
        print(f"  TIMEOUT: {test_file}")
    except Exception as e:
        results.append((test_file, 0, 0, f'EXC: {e}', None))
        total_errors += 1
        print(f"  EXC: {test_file}: {e}")

# Summary
print("=" * 60)
print(f"SUMMARY: {len(expected_tests)} expected test files "
      f"({len(unit_tests)} present, {len(missing_tests)} missing)")
print(f"  Passed checks: {total_passed}")
print(f"  Failed checks: {total_failed}")
print(f"  Error files:   {total_errors}")
print(f"  OK files:      {sum(1 for r in results if r[3] == 'OK')}")
print("=" * 60)

# Show all results
print("\nAll results:")
for f, p, fl, s, rc in results:
    icon = '✅' if s == 'OK' else '❌'
    rc_s = '' if rc is None else f', exit={rc}'
    print(f"  {icon} {f}: {p} passed, {fl} failed [{s}{rc_s}]")

# Exit code: 1 if any check failed, any file errored, or expected files are missing
sys.exit(1 if (total_failed or total_errors or missing_tests) else 0)
