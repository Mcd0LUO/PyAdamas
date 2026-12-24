package main

import (
	"fmt"
	"strconv"
	"strings"
)

const N = 220000
const fnvOffset = 2166136261
const fnvPrime = 16777619
const lcgMod = int64(1) << 31

func fnvText(h uint64, text string) uint64 {
	for i := 0; i < len(text); i++ {
		h ^= uint64(text[i])
		h *= fnvPrime
	h &= 0xffffffff
	}
	return h
}

func main() {
	totalLen := int64(0)
	contentHash := uint64(fnvOffset)
	lastLine := ""

	for seed := int64(0); seed < N; seed++ {
		x := seed
		parts := make([]string, 0, 60)
		for i := 0; i < 60; i++ {
			x = (x*1103515245 + 12345) % lcgMod
			parts = append(parts, strconv.Itoa(int(x%10)))
		}
		line := strings.Join(parts, "")

		out := make([]string, len(line))
		for i := 0; i < len(line); i++ {
			if line[i] == '0' {
				out[i] = "_"
			} else {
				out[i] = string(line[i])
			}
		}
		transformed := strings.Join(out, "")

		totalLen += int64(len(transformed))
		contentHash = fnvText(contentHash, transformed+"\n")
		lastLine = transformed
	}

	fmt.Println("P36_STRING")
	fmt.Println("N=" + strconv.Itoa(N))
	fmt.Println("total_len=" + strconv.FormatInt(totalLen, 10))
	fmt.Printf("content_hash=%08x\n", contentHash)
	fmt.Println("last_len=" + strconv.Itoa(len(lastLine)))
	fmt.Println("last_line=" + lastLine)
	fmt.Println()
}
