package main

import (
	"fmt"
	"sort"
	"strconv"
	"strings"
)

type rec struct {
	a, b, c int64
}

func numericKernel(n int64, acc uint32) uint32 {
	h := acc
	x := uint64(1234567)
	f := 0.0
	for i := int64(0); i < n; i++ {
		x = (x*1103515245 + 12345) & 0x7fffffff
		m := x & 3
		if m == 0 {
			h ^= uint32(x >> 2)
		} else if m == 1 {
			h += uint32(x)
		} else {
			h = h*3 + uint32(x&65535)
		}
		f += 1.0 / float64((i&1023)+1)
	}
	return h ^ uint32(f*1000.0)
}

func sortKernel(rounds int, acc uint32) uint32 {
	h := acc
	for seed := 0; seed < rounds; seed++ {
		rows := make([]rec, 0, 500)
		x := int64(seed)
		for i := 0; i < 500; i++ {
			x = (x*1103515245 + 12345) % 2147483648
			a := x % 1000
			x = (x*1103515245 + 12345) % 2147483648
			b := x % 1000
			rows = append(rows, rec{a, b, a + b})
		}
		sort.Slice(rows, func(i, j int) bool {
			if rows[i].a != rows[j].a {
				return rows[i].a < rows[j].a
			}
			if rows[i].b != rows[j].b {
				return rows[i].b < rows[j].b
			}
			return rows[i].c < rows[j].c
		})
		for i := 0; i < 500; i++ {
			h = uint32(uint64(h)*31 + uint64(rows[i].a)*1000003 + uint64(rows[i].b)*1009 + uint64(rows[i].c))
		}
	}
	return h
}

func stringKernel(rounds int, acc uint32) uint32 {
	h := acc
	totalLen := int64(0)
	for seed := 0; seed < rounds; seed++ {
		x := int64(seed)
		parts := make([]string, 0, 60)
		for i := 0; i < 60; i++ {
			x = (x*1103515245 + 12345) % 2147483648
			parts = append(parts, strconv.Itoa(int(x%10)))
		}
		line := strings.Join(parts, "")
		out := make([]string, 60)
		for i := 0; i < 60; i++ {
			if line[i] == '0' {
				out[i] = "_"
			} else {
				out[i] = string(line[i])
			}
		}
		transformed := strings.Join(out, "")
		totalLen += int64(len(transformed))
		for i := 0; i < len(transformed); i++ {
			h = (h ^ uint32(transformed[i])) * 16777619
		}
		h = (h ^ 10) * 16777619
	}
	return h ^ uint32(totalLen)
}

func main() {
	h := numericKernel(2000000, 2166136261)
	h = sortKernel(1200, h)
	h = stringKernel(60000, h)
	fmt.Println(h)
}
