package main

import (
	"fmt"
	"strconv"
)

const N = 780000
const fnvOffset = 2166136261
const fnvPrime = 16777619

func fnvInt(h uint64, v int64) uint64 {
	text := strconv.FormatInt(v, 10) + "\n"
	for i := 0; i < len(text); i++ {
		h ^= uint64(text[i])
		h *= fnvPrime
	h &= 0xffffffff
	}
	return h
}

func fibMemo(n int, memo map[int]int64) int64 {
	if n < 2 {
		return int64(n)
	}
	if v, ok := memo[n]; ok {
		return v
	}
	v := fibMemo(n-1, memo) + fibMemo(n-2, memo)
	memo[n] = v
	return v
}

func main() {
	total := int64(0)
	last := make(map[int]int64)
	for r := 0; r < N; r++ {
		memo := make(map[int]int64)
		total += fibMemo(25, memo)
		last = memo
	}

	digest := uint64(fnvOffset)
	for key := 0; key <= 25; key++ {
		value := int64(key)
		if key >= 2 {
			value = last[key]
		}
		digest = fnvInt(digest, value)
	}

	fmt.Println("P36_MEMO")
	fmt.Println("N=" + strconv.Itoa(N))
	fmt.Println("total=" + strconv.FormatInt(total, 10))
	fmt.Printf("memo_hash=%08x\n", digest)
	fmt.Println()
}
