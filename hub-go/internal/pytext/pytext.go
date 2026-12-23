// Package pytext mirrors Python str whitespace handling so both hubs read the same input the same way.
//
// Python str.isspace() and Go unicode.IsSpace differ on exactly U+001C–001F (Python treats the
// information separators as whitespace). Every hub check that the Python hub writes as x.strip()
// uses Strip / IsBlank here instead of strings.TrimSpace (TASK-2026-11-27-claude-plex-004).
package pytext

import (
	"errors"
	"math/big"
	"strings"
	"unicode"
	"unicode/utf8"
)

// IsSpace reports whether r is whitespace for Python str.isspace().
func IsSpace(r rune) bool {
	return unicode.IsSpace(r) || r >= 0x1c && r <= 0x1f
}

// Strip is Python str.strip() with no arguments.
func Strip(s string) string { return strings.TrimFunc(s, IsSpace) }

// RStrip is Python str.rstrip() with no arguments.
func RStrip(s string) string { return strings.TrimRightFunc(s, IsSpace) }

// IsBlank reports whether Python `not s.strip()` holds.
func IsBlank(s string) bool { return Strip(s) == "" }

// ParseInt mirrors Python int(s) for base 10 query values: surrounding Unicode whitespace
// (except U+001C-001F, which Python int() rejects), optional sign, underscores between
// decimal digits, and any Unicode decimal (Nd) digit.
func ParseInt(s string) (*big.Int, error) {
	// Python int() trims unicode.IsSpace (not the extra information separators of str.strip).
	s = strings.TrimFunc(s, unicode.IsSpace)
	if s == "" {
		return nil, errors.New("invalid literal for int() with base 10")
	}
	negative := false
	if s[0] == '+' || s[0] == '-' {
		negative = s[0] == '-'
		s = s[1:]
	}
	if s == "" {
		return nil, errors.New("invalid literal for int() with base 10")
	}
	digits := make([]byte, 0, len(s))
	lastWasDigit := false
	sawDigit := false
	for len(s) > 0 {
		r, size := utf8.DecodeRuneInString(s)
		s = s[size:]
		if r == '_' {
			if !lastWasDigit {
				return nil, errors.New("invalid literal for int() with base 10")
			}
			lastWasDigit = false
			continue
		}
		digit, ok := decimalDigitValue(r)
		if !ok {
			return nil, errors.New("invalid literal for int() with base 10")
		}
		digits = append(digits, byte('0'+digit))
		sawDigit = true
		lastWasDigit = true
	}
	if !sawDigit || !lastWasDigit {
		return nil, errors.New("invalid literal for int() with base 10")
	}
	n, ok := new(big.Int).SetString(string(digits), 10)
	if !ok {
		return nil, errors.New("invalid literal for int() with base 10")
	}
	if negative {
		n.Neg(n)
	}
	return n, nil
}

func decimalDigitValue(r rune) (int, bool) {
	if r < 0x80 {
		if r >= '0' && r <= '9' {
			return int(r - '0'), true
		}
		return 0, false
	}
	for _, rg := range unicode.Nd.R16 {
		if r < rune(rg.Lo) || r > rune(rg.Hi) {
			continue
		}
		if rg.Stride != 1 {
			if (r-rune(rg.Lo))%rune(rg.Stride) != 0 {
				return 0, false
			}
			return int((r-rune(rg.Lo))/rune(rg.Stride)) % 10, true
		}
		return int(r-rune(rg.Lo)) % 10, true
	}
	for _, rg := range unicode.Nd.R32 {
		if r < rune(rg.Lo) || r > rune(rg.Hi) {
			continue
		}
		if rg.Stride != 1 {
			if (r-rune(rg.Lo))%rune(rg.Stride) != 0 {
				return 0, false
			}
			return int((r-rune(rg.Lo))/rune(rg.Stride)) % 10, true
		}
		return int(r-rune(rg.Lo)) % 10, true
	}
	return 0, false
}
