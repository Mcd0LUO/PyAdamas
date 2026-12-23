package main

import (
	"fmt"
	"strconv"
)

const N = 104000
const steps = 200
const fnvOffset = 2166136261
const fnvPrime = 16777619

type Item struct {
	arrival int64
	delay   int64
}

func fnvInt(h uint64, v int64) uint64 {
	text := strconv.FormatInt(v, 10) + "\n"
	for i := 0; i < len(text); i++ {
		h ^= uint64(text[i])
		h *= fnvPrime
	h &= 0xffffffff
	}
	return h
}

func simulate() (int64, uint64, int, uint64) {
	pending := make([]Item, 0, 64)
	done := int64(0)
	dequeuedHash := uint64(fnvOffset)

	for t := int64(0); t < steps; t++ {
		if t%3 == 0 {
			pending = append(pending, Item{t, 3 + t%4})
		}

		head := 0
		for head < len(pending) {
			item := pending[head]
			if item.arrival+item.delay <= t {
				done++
				dequeuedHash = fnvInt(dequeuedHash, item.arrival)
				head++
			} else {
				break
			}
		}

		if head > 0 {
			rest := make([]Item, len(pending)-head)
			copy(rest, pending[head:])
			pending = rest
		}
	}

	tailHash := uint64(fnvOffset)
	for _, item := range pending {
		tailHash = fnvInt(tailHash, item.arrival)
	}
	return done, dequeuedHash, len(pending), tailHash
}

func main() {
	doneTotal := int64(0)
	finalCountTotal := 0
	dequeuedHash := uint64(fnvOffset)
	finalHash := uint64(fnvOffset)

	for r := 0; r < N; r++ {
		done, dh, count, fh := simulate()
		doneTotal += done
		finalCountTotal += count
		dequeuedHash = dh
		finalHash = fh
	}

	fmt.Println("P36_QUEUE")
	fmt.Println("N=" + strconv.Itoa(N))
	fmt.Println("done=" + strconv.FormatInt(doneTotal, 10))
	fmt.Printf("dequeued_hash=%08x\n", dequeuedHash)
	fmt.Println("final_count=" + strconv.Itoa(finalCountTotal))
	fmt.Printf("final_hash=%08x\n", finalHash)
	fmt.Println()
}
