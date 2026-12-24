// Built for x86_64 and shipped in arm64 images: it prints its name if this machine runs it.
package main

import "os"

func main() { os.Stdout.WriteString("x86_64\n") }
