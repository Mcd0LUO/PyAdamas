package main

import (
	"fmt"
	"sort"
	"strconv"
)

const N = 15600
const fnvOffset = 2166136261
const fnvPrime = 16777619
const lcgMod = int64(1) << 31

type Record struct {
	a, b, c int64
}

func fnvText(h uint64, text string) uint64 {
	for i := 0; i < len(text); i++ {
		h ^= uint64(text[i])
		h *= fnvPrime
	h &= 0xffffffff
	}
	return h
}

func makeRecords(seed int64) []Record {
	out := make([]Record, 0, 500)
	x := seed
	for i := 0; i < 500; i++ {
		x = (x*1103515245 + 12345) % lcgMod
		a := x % 1000
		x = (x*1103515245 + 12345) % lcgMod
		b := x % 1000
		out = append(out, Record{a, b, a + b})
	}
	return out
}

func main() {
	total := int64(0)
	digest := uint64(fnvOffset)
	var last []Record

	for seed := int64(0); seed < N; seed++ {
		records := makeRecords(seed)
		sort.Slice(records, func(i, j int) bool {
			if records[i].a != records[j].a {
				return records[i].a < records[j].a
			}
			if records[i].b != records[j].b {
				return records[i].b < records[j].b
			}
			return records[i].c < records[j].c
		})
		last = records
		for _, r := range records {
			total += r.c
			line := strconv.FormatInt(r.a, 10) + "," +
				strconv.FormatInt(r.b, 10) + "," +
				strconv.FormatInt(r.c, 10) + "\n"
			digest = fnvText(digest, line)
		}
	}

	fmt.Println("P36_SORT")
	fmt.Println("N=" + strconv.Itoa(N))
	fmt.Println("sum=" + strconv.FormatInt(total, 10))
	fmt.Printf("record_hash=%08x\n", digest)
	fmt.Println("last_count=" + strconv.Itoa(len(last)))
	for _, r := range last {
		fmt.Printf("%d,%d,%d\n", r.a, r.b, r.c)
	}
	fmt.Println()
}
