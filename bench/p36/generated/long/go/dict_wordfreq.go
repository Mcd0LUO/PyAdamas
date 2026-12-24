package main

import (
	"fmt"
	"sort"
	"strconv"
)

const N = 14000
const fnvOffset = 2166136261
const fnvPrime = 16777619
const lcgMod = int64(1) << 31

var words = []string{
	"alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
	"iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi",
}

type row struct {
	negCount int64
	word     string
	count    int64
}

func fnvText(h uint64, text string) uint64 {
	for i := 0; i < len(text); i++ {
		h ^= uint64(text[i])
		h *= fnvPrime
	h &= 0xffffffff
	}
	return h
}

func main() {
	totalWords := int64(0)
	entryHash := uint64(fnvOffset)
	top3Hash := uint64(fnvOffset)
	var last []row

	for seed := int64(0); seed < N; seed++ {
		x := seed
		counts := make(map[string]int64)
		for i := 0; i < 400; i++ {
			x = (x*1103515245 + 12345) % lcgMod
			counts[words[x%16]]++
		}
		totalWords += 400

		rows := make([]row, 0, len(counts))
		for word, count := range counts {
			rows = append(rows, row{-count, word, count})
		}
		sort.Slice(rows, func(i, j int) bool {
			if rows[i].negCount != rows[j].negCount {
				return rows[i].negCount < rows[j].negCount
			}
			return rows[i].word < rows[j].word
		})
		last = rows

		for _, r := range rows {
			entryHash = fnvText(entryHash, r.word+","+
				strconv.FormatInt(r.count, 10)+"\n")
		}
		for i := 0; i < 3; i++ {
			top3Hash = fnvText(top3Hash, rows[i].word+"\n")
		}
	}

	fmt.Println("P36_WORDFREQ")
	fmt.Println("N=" + strconv.Itoa(N))
	fmt.Println("words=" + strconv.FormatInt(totalWords, 10))
	fmt.Printf("entry_hash=%08x\n", entryHash)
	fmt.Printf("top3_hash=%08x\n", top3Hash)
	fmt.Println("last_count=" + strconv.Itoa(len(last)))
	for _, r := range last {
		fmt.Println(r.word + "," + strconv.FormatInt(r.count, 10))
	}
	fmt.Println()
}
