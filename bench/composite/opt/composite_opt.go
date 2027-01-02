package main

import "fmt"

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

func radixSortU64(a []uint64) {
	var tmp [500]uint64
	src := a
	dst := tmp[:]
	for shift := uint(0); shift < 20; shift += 7 {
		var count [128]int
		for i := 0; i < 500; i++ {
			count[(src[i]>>shift)&127]++
		}
		sum := 0
		for i := 0; i < 128; i++ {
			c := count[i]
			count[i] = sum
			sum += c
		}
		for i := 0; i < 500; i++ {
			d := (src[i] >> shift) & 127
			dst[count[d]] = src[i]
			count[d]++
		}
		src, dst = dst, src
	}
	if &src[0] != &a[0] {
		copy(a, src)
	}
}

func sortKernel(rounds int, acc uint32) uint32 {
	h := acc
	var rows [500]uint64
	for seed := 0; seed < rounds; seed++ {
		x := uint64(seed)
		for i := 0; i < 500; i++ {
			x = (x*1103515245 + 12345) & 0x7fffffff
			a := x % 1000
			x = (x*1103515245 + 12345) & 0x7fffffff
			b := x % 1000
			rows[i] = (a << 10) | b
		}
		radixSortU64(rows[:])
		for i := 0; i < 500; i++ {
			k := rows[i]
			a := k >> 10
			b := k & 1023
			h = uint32(uint64(h)*31 + a*1000003 + b*1009 + (a + b))
		}
	}
	return h
}

func stringKernel(rounds int, acc uint32) uint32 {
	h := acc
	totalLen := int64(0)
	var buf [60]byte
	for seed := 0; seed < rounds; seed++ {
		x := uint64(seed)
		for i := 0; i < 60; i++ {
			x = (x*1103515245 + 12345) & 0x7fffffff
			buf[i] = byte(48 + (x % 10))
		}
		totalLen += 60
		for i := 0; i < 60; i++ {
			b := buf[i]
			if b == 48 {
				b = 95
			}
			h = (h ^ uint32(b)) * 16777619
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
