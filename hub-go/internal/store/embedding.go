package store

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"net/http"
	"os"
	"sort"
	"strings"
	"sync"
	"time"
)

type embeddingDocument struct{ Key, Text string }
type embeddingRequest struct {
	Model string   `json:"model"`
	Input []string `json:"input"`
}
type embeddingItem struct {
	Index     int       `json:"index"`
	Embedding []float64 `json:"embedding"`
}
type embeddingResponse struct {
	Data []embeddingItem `json:"data"`
}

var embeddingCache = struct {
	sync.Mutex
	values map[string][]float64
}{values: map[string][]float64{}}

func embeddingConfig() (string, string) {
	url := strings.TrimRight(strings.TrimSpace(os.Getenv("WORKFLOW_HUB_EMBEDDING_URL")), "/")
	model := strings.TrimSpace(os.Getenv("WORKFLOW_HUB_EMBEDDING_MODEL"))
	if model == "" {
		model = "exp-models/dragonkue-KoEn-E5-Tiny"
	}
	return url, model
}

func requestEmbeddings(base, model string, inputs []string) ([][]float64, bool) {
	body, err := json.Marshal(embeddingRequest{Model: model, Input: inputs})
	if err != nil {
		return nil, false
	}
	req, err := http.NewRequest(http.MethodPost, base+"/v1/embeddings", bytes.NewReader(body))
	if err != nil {
		return nil, false
	}
	req.Header.Set("Content-Type", "application/json")
	client := &http.Client{Timeout: 8 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return nil, false
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, false
	}
	var payload embeddingResponse
	if json.NewDecoder(resp.Body).Decode(&payload) != nil || len(payload.Data) != len(inputs) {
		return nil, false
	}
	sort.Slice(payload.Data, func(i, j int) bool { return payload.Data[i].Index < payload.Data[j].Index })
	result := make([][]float64, len(inputs))
	for i, item := range payload.Data {
		if item.Index != i {
			return nil, false
		}
		if len(item.Embedding) != 384 {
			return nil, false
		}
		norm := 0.0
		for _, value := range item.Embedding {
			if math.IsNaN(value) || math.IsInf(value, 0) {
				return nil, false
			}
			norm += value * value
		}
		if norm == 0 {
			return nil, false
		}
		norm = math.Sqrt(norm)
		for j := range item.Embedding {
			item.Embedding[j] /= norm
		}
		result[i] = item.Embedding
	}
	return result, true
}

func semanticScores(query string, docs []embeddingDocument) (map[string]float64, bool) {
	base, model := embeddingConfig()
	if base == "" || len(docs) == 0 {
		return nil, false
	}
	keys := make([]string, len(docs))
	missing := []int{}
	embeddingCache.Lock()
	for i, doc := range docs {
		sum := sha256.Sum256([]byte(doc.Text))
		keys[i] = base + ":" + model + ":" + hex.EncodeToString(sum[:])
		if _, ok := embeddingCache.values[keys[i]]; !ok {
			missing = append(missing, i)
		}
	}
	embeddingCache.Unlock()
	for start := 0; start < len(missing); start += 32 {
		end := min(start+32, len(missing))
		batch := missing[start:end]
		inputs := make([]string, len(batch))
		for j, index := range batch {
			text := docs[index].Text
			if runes := []rune(text); len(runes) > 5000 {
				text = string(runes[:5000])
			}
			inputs[j] = "passage: " + text
		}
		vectors, ok := requestEmbeddings(base, model, inputs)
		if !ok {
			return nil, false
		}
		embeddingCache.Lock()
		for j, index := range batch {
			embeddingCache.values[keys[index]] = vectors[j]
		}
		for len(embeddingCache.values) > 4096 {
			for key := range embeddingCache.values {
				delete(embeddingCache.values, key)
				break
			}
		}
		embeddingCache.Unlock()
	}
	if len(query) > 1500 {
		query = string([]rune(query)[:1500])
	}
	qvecs, ok := requestEmbeddings(base, model, []string{"query: " + query})
	if !ok || len(qvecs) != 1 {
		return nil, false
	}
	out := map[string]float64{}
	embeddingCache.Lock()
	defer embeddingCache.Unlock()
	for i, doc := range docs {
		vec := embeddingCache.values[keys[i]]
		score := 0.0
		for j := range vec {
			score += qvecs[0][j] * vec[j]
		}
		out[doc.Key] = score
	}
	return out, true
}
