# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 alibaba/open-code-review Contributors

import ctypes
import json
import pathlib
import subprocess
import sys
import tempfile

def run():
    root = pathlib.Path(subprocess.check_output(['go', 'env', 'GOROOT'], text=True).strip())
    temp = pathlib.Path(tempfile.mkdtemp())
    runtime = root / 'src' / 'runtime'
    if sys.platform == 'win32':
        size = ctypes.c_uint32(0)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        context = ctypes.c_void_p()
        kernel.InitializeContext(None, 0x10005f, ctypes.byref(context), ctypes.byref(size))
        kernel.GetEnabledXStateFeatures.restype = ctypes.c_uint64
        print('CONTEXT bytes', size.value, 'XSTATE mask', hex(kernel.GetEnabledXStateFeatures()), flush=True)
    stack = runtime / 'stack.go'
    src = stack.read_text()
    assert src.count('goos.IsWindows*4096') == 1
    replacement = temp / 'stack.go'
    replacement.write_text(src.replace('goos.IsWindows*4096', 'goos.IsWindows*14336'))
    overlays = {str(stack): str(replacement)}
    # An additional instrumented build identifies normally recovered hardware faults.
    signal = runtime / ('signal_windows.go' if sys.platform == 'win32' else 'signal_unix.go')
    trace = temp / signal.name
    src = signal.read_text()
    marker = 'func sigpanic() {'
    assert src.count(marker) == 1
    trace.write_text(src.replace(marker, marker + """
    {
        var pcs [28]uintptr
        n := callers(1, pcs[:])
        print("FAULT_TRACE ")
        for _, pc := range pcs[:n] {
            print(funcname(findfunc(pc-1)), " ")
        }
        println()
    }
"""))
    failures = []
    for mode in ['stock', 'reserve', 'trace']:
        opts = []
        if mode != 'stock':
            if mode == 'trace':
                overlays[str(signal)] = str(trace)
            overlay = temp / (mode + '.json')
            overlay.write_text(json.dumps({'Replace': overlays}))
            opts = ['-overlay=' + str(overlay)]
        exe = temp / (mode + '.exe')
        probe = temp / (mode + '-probe.exe')
        subprocess.run(['go', 'build', *opts, '-o', str(probe), './.diagnostic/probe.go'], check=True)
        subprocess.run(['go', 'test', '-c', *opts, '-o', str(exe), './internal/llm'], check=True)
        for label, command in [('panic', [str(probe), 'panic']), ('fault', [str(probe), 'fault']),
                               ('llm', [str(exe), '-test.v', '-test.count=1', '-test.timeout=3m'])]:
            proc = subprocess.run(command, cwd='internal/llm', stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, errors='replace', timeout=210)
            lines = proc.stdout.splitlines()
            events = [line for line in lines if 'FAULT_TRACE ' in line]
            print('RESULT', mode, label, 'exit', proc.returncode, 'fault_traces', len(events), flush=True)
            if proc.returncode:
                failures.append((mode, label, proc.returncode))
                for line in [x for x in lines if x.startswith(('=== RUN', '=== CONT', '--- FAIL', 'fatal error:', 'stack: frame', 'runtime.hexdumpWords', 'panic:', 'panic during panic'))][-18:]:
                    print(line)
            if label == 'llm':
                for event in list(dict.fromkeys(events))[:15]:
                    print(event)
            if label != 'llm' and not proc.returncode:
                assert 'PROBE_PASS' in proc.stdout
            if mode == 'trace' and label == 'fault' and not events:
                raise RuntimeError('Instrumentation control did not record any faults')
    print('NONZERO_RUNS', failures, flush=True)
    if failures:
        sys.exit(1)

if __name__ == '__main__':
    run()
