// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 alibaba/open-code-review Contributors

// Isolated runtime diagnostic. Not part of the OCR implementation.
package main

import (
	"fmt"
	"os"
	"runtime"
)

//go:noinline
func nilWrite(p *int) {
	*p = 7
}

//go:noinline
func descend(depth int, hardware bool) {
	var pad [128]byte
	if depth == 0 {
		if hardware {
			nilWrite(nil)
		} else {
			panic("control")
		}
	} else {
		descend(depth-1, hardware)
	}
	runtime.KeepAlive(&pad)
}

func main() {
	if len(os.Args) != 2 || (os.Args[1] != "panic" && os.Args[1] != "fault") {
		fmt.Fprintln(os.Stderr, "usage: probe panic|fault")
		os.Exit(2)
	}
	hardware := os.Args[1] == "fault"
	for i := 0; i < 256; i++ {
		done := make(chan any, 1)
		go func(depth int) {
			defer func() { done <- recover() }()
			descend(depth, hardware)
		}(i % 64)
		p := <-done
		if hardware {
			if _, ok := p.(runtime.Error); !ok {
				fmt.Fprintf(os.Stderr, "unexpected recovery: %T %v\n", p, p)
				os.Exit(1)
			}
		} else if p != "control" {
			fmt.Fprintf(os.Stderr, "unexpected control recovery: %v\n", p)
			os.Exit(1)
		}
	}
	fmt.Printf("PROBE_PASS mode=%s recovered=256\n", os.Args[1])
}
