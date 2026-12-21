package store

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"unicode/utf8"
)

func TestSemanticScoresUsesE5PrefixesAndRanksDocuments(t *testing.T) {
	var seen []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/v1/embeddings" {
			t.Errorf("path = %s", r.URL.Path)
		}
		var request embeddingRequest
		if err := json.NewDecoder(r.Body).Decode(&request); err != nil {
			t.Fatal(err)
		}
		if request.Model != "fixture-e5" {
			t.Errorf("model = %q", request.Model)
		}
		seen = append(seen, request.Input...)
		data := make([]embeddingItem, len(request.Input))
		for i, input := range request.Input {
			vector := make([]float64, 384)
			if strings.HasPrefix(input, "query: ") || strings.Contains(input, "match") {
				vector[0] = 1
			} else {
				vector[1] = 1
			}
			data[i] = embeddingItem{Index: i, Embedding: vector}
		}
		_ = json.NewEncoder(w).Encode(embeddingResponse{Data: data})
	}))
	defer server.Close()
	t.Setenv("WORKFLOW_HUB_EMBEDDING_URL", server.URL)
	t.Setenv("WORKFLOW_HUB_EMBEDDING_MODEL", "fixture-e5")
	embeddingCache.Lock()
	embeddingCache.values = map[string][]float64{}
	embeddingCache.Unlock()
	scores, ok := semanticScores("질의", []embeddingDocument{{Key: "a", Text: "match document"}, {Key: "b", Text: "other document"}})
	if !ok || scores["a"] <= scores["b"] {
		t.Fatalf("scores = %#v, ok = %v", scores, ok)
	}
	if len(seen) != 3 || !strings.HasPrefix(seen[0], "passage: ") || !strings.HasPrefix(seen[2], "query: ") {
		t.Fatalf("inputs = %#v", seen)
	}
	if os.Getenv("WORKFLOW_HUB_EMBEDDING_MODEL") != "fixture-e5" {
		t.Fatal("model env was not set")
	}
}

func TestSemanticScoresTruncatesDocumentTextByRunes(t *testing.T) {
	var input string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var request embeddingRequest
		if err := json.NewDecoder(r.Body).Decode(&request); err != nil {
			t.Fatal(err)
		}
		if strings.HasPrefix(request.Input[0], "passage: ") {
			input = request.Input[0]
		}
		data := make([]embeddingItem, len(request.Input))
		for i := range request.Input {
			vector := make([]float64, 384)
			vector[0] = 1
			data[i] = embeddingItem{Index: i, Embedding: vector}
		}
		_ = json.NewEncoder(w).Encode(embeddingResponse{Data: data})
	}))
	defer server.Close()
	t.Setenv("WORKFLOW_HUB_EMBEDDING_URL", server.URL)
	t.Setenv("WORKFLOW_HUB_EMBEDDING_MODEL", "fixture-e5")
	embeddingCache.Lock()
	embeddingCache.values = map[string][]float64{}
	embeddingCache.Unlock()
	long := strings.Repeat("가", 5001)
	if _, ok := semanticScores("질의", []embeddingDocument{{Key: "a", Text: long}}); !ok {
		t.Fatal("semanticScores failed")
	}
	if !utf8.ValidString(input) || input != "passage: "+strings.Repeat("가", 5000) {
		t.Fatalf("invalid truncated input: runes=%d valid=%v", utf8.RuneCountInString(input), utf8.ValidString(input))
	}
}
