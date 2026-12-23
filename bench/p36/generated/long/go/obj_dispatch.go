package main

import (
	"fmt"
	"strconv"
)

const N = 2560000
const fnvOffset = 2166136261
const fnvPrime = 16777619

type Shape interface {
	Area() int64
}

type Empty struct{}

func (e *Empty) Area() int64 { return 0 }

type Rect struct {
	w, h int64
}

func (r *Rect) Area() int64 { return r.w * r.h }

type Square struct {
	s int64
}

func (s *Square) Area() int64 { return s.s * s.s }

func fnvInt(h uint64, v int64) uint64 {
	text := strconv.FormatInt(v, 10) + "\n"
	for i := 0; i < len(text); i++ {
		h ^= uint64(text[i])
		h *= fnvPrime
	h &= 0xffffffff
	}
	return h
}

func main() {
	shapes := make([]Shape, 0, 100)
	for i := int64(0); i < 100; i++ {
		if i%3 == 0 {
			shapes = append(shapes, &Empty{})
		} else if i%3 == 1 {
			shapes = append(shapes, &Rect{i, i + 1})
		} else {
			shapes = append(shapes, &Square{i})
		}
	}

	total := int64(0)
	digest := uint64(fnvOffset)
	for r := 0; r < N; r++ {
		for _, shape := range shapes {
			area := shape.Area()
			total += area
			digest = fnvInt(digest, area)
		}
	}

	fmt.Println("P36_OBJ")
	fmt.Println("N=" + strconv.Itoa(N))
	fmt.Println("total=" + strconv.FormatInt(total, 10))
	fmt.Printf("area_hash=%08x\n", digest)
	fmt.Println()
}
