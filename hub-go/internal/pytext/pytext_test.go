package pytext

import (
	"math/big"
	"testing"
	"unicode"
)

// The whitespace set must be exactly Python's str.isspace() — listed from CPython 3.14.
func TestIsSpaceMatchesPython(t *testing.T) {
	want := map[rune]bool{}
	for _, r := range []rune{0x9, 0xa, 0xb, 0xc, 0xd, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0, 0x1680,
		0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a,
		0x2028, 0x2029, 0x202f, 0x205f, 0x3000} {
		want[r] = true
	}
	for r := rune(0); r < 0x110000; r++ {
		if IsSpace(r) != want[r] {
			t.Fatalf("IsSpace(%#x) = %v, Python says %v", r, IsSpace(r), want[r])
		}
	}
	if !IsBlank("\x1c\x1d \t") || IsBlank("a") || Strip("\x1fab\x1e") != "ab" || RStrip("a\x1c") != "a" {
		t.Fatal("Strip / RStrip / IsBlank")
	}
}

func TestParseIntMatchesPython(t *testing.T) {
	valid := map[string]string{
		"1_0": "10", "+2": "2", "-1": "-1", "0_0": "0", "000": "0",
		" 3 ": "3", "\u00a02": "2", "\u20032": "2", "\u30002": "2", "\u00852": "2",
		"\u0661": "1", "\uff12": "2", "\U0001d7cf": "1", "\u0661_\u0662": "12",
		"999999999999999999999999999999": "999999999999999999999999999999",
	}
	for input, want := range valid {
		got, err := ParseInt(input)
		if err != nil {
			t.Fatalf("ParseInt(%q) error: %v", input, err)
		}
		wantInt, _ := new(big.Int).SetString(want, 10)
		if got.Cmp(wantInt) != 0 {
			t.Fatalf("ParseInt(%q) = %s, want %s", input, got, want)
		}
	}
	invalid := []string{"", " ", "+-", "--1", "1__0", "_1", "1_", "1 0", "\x1c2", "\x1d2", "\x1e2", "\x1f2", "\u00b2"}
	for _, input := range invalid {
		if got, err := ParseInt(input); err == nil {
			t.Fatalf("ParseInt(%q) = %s, want error", input, got)
		}
	}
}

func TestParseIntUnicode16DecimalDigits(t *testing.T) {
	for _, rg := range []struct{ lo, hi rune }{
		{0x10D40, 0x10D49}, {0x116D0, 0x116E3}, {0x11BF0, 0x11BF9}, {0x16130, 0x16139},
		{0x16D70, 0x16D79}, {0x1CCF0, 0x1CCF9}, {0x1E5F1, 0x1E5FA},
	} {
		for r := rg.lo; r <= rg.hi; r++ {
			want := int(r-rg.lo) % 10
			got, err := ParseInt(string(r))
			if err != nil {
				t.Fatalf("ParseInt(U+%04X) error: %v", r, err)
			}
			if got.Int64() != int64(want) {
				t.Fatalf("ParseInt(U+%04X) = %s, want %d", r, got, want)
			}
		}
	}
}

func TestParseIntAllDecimalDigitBlocks(t *testing.T) {
	block := func(lo, hi rune, stride int) {
		for r, want := lo, 0; r <= hi; r, want = r+rune(stride), want+1 {
			got, err := ParseInt(string(r))
			if err != nil {
				t.Fatalf("ParseInt(%q) error: %v", string(r), err)
			}
			if got.Int64() != int64(want%10) {
				t.Fatalf("ParseInt(%q) = %s, want %d", string(r), got, want%10)
			}
		}
	}
	for _, rg := range unicode.Nd.R16 {
		if rg.Stride == 1 && rg.Hi-rg.Lo >= 9 {
			block(rune(rg.Lo), rune(rg.Hi), int(rg.Stride))
		}
	}
	for _, rg := range unicode.Nd.R32 {
		if rg.Stride == 1 && rg.Hi-rg.Lo >= 9 {
			block(rune(rg.Lo), rune(rg.Hi), int(rg.Stride))
		}
	}
}
