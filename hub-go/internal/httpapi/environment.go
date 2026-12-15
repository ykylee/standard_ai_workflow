package httpapi

import (
	"encoding/json"
	"io"
	"net"
	"net/http"
	"strings"
	"time"

	"github.com/ykylee/standard_ai_workflow/hub-go/internal/store"
)

type environmentRegisterRequest struct {
	Name        string `json:"name"`
	HostLabel   string `json:"host_label"`
	ClientLabel string `json:"client_label"`
}

func (s *Server) allowEnvironmentRegistration(r *http.Request, now time.Time) bool {
	forwarded := strings.Split(r.Header.Get("X-Forwarded-For"), ",")
	remote := ""
	if len(forwarded) > 1 || (len(forwarded) == 1 && strings.TrimSpace(forwarded[0]) != "") {
		remote = strings.TrimSpace(forwarded[len(forwarded)-1]) // trusted reverse proxy appends the direct client address
	}
	if remote == "" {
		remote, _, _ = net.SplitHostPort(r.RemoteAddr)
	}
	if remote == "" {
		remote = "unknown"
	}
	s.environmentRegisterMu.Lock()
	defer s.environmentRegisterMu.Unlock()
	cutoff := now.Add(-time.Hour)
	prior := s.environmentRegistrations[remote]
	kept := prior[:0]
	for _, stamp := range prior {
		if stamp.After(cutoff) {
			kept = append(kept, stamp)
		}
	}
	if len(s.environmentRegistrations) > 4096 {
		for key, stamps := range s.environmentRegistrations {
			live := stamps[:0]
			for _, stamp := range stamps {
				if stamp.After(cutoff) {
					live = append(live, stamp)
				}
			}
			if len(live) == 0 {
				delete(s.environmentRegistrations, key)
			} else {
				s.environmentRegistrations[key] = live
			}
		}
	}
	if len(kept) >= 5 {
		s.environmentRegistrations[remote] = kept
		return false
	}
	s.environmentRegistrations[remote] = append(kept, now)
	return true
}

func decodeEnvironmentBody(w http.ResponseWriter, r *http.Request, max int64, target any) error {
	r.Body = http.MaxBytesReader(w, r.Body, max)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	if err := dec.Decode(target); err != nil {
		return err
	}
	var extra any
	if err := dec.Decode(&extra); err != io.EOF {
		return store.InvalidField("body", "JSON 객체 하나만 보내야 해요")
	}
	return nil
}

func (s *Server) handleEnvironmentRegister(w http.ResponseWriter, r *http.Request) {
	s.writeHubHeaders(w)
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Pragma", "no-cache")
	now := s.cfg.Clock().UTC().Truncate(time.Second)
	if !s.allowEnvironmentRegistration(r, now) {
		writeJSONResponse(w, http.StatusTooManyRequests, map[string]any{"error_code": "environment_registration_rate_limited", "message": "이 주소의 환경 등록 한도에 도달했어요"})
		return
	}
	var body environmentRegisterRequest
	if err := decodeEnvironmentBody(w, r, 4096, &body); err != nil {
		if he, ok := store.AsHubError(err); ok {
			writeJSONResponse(w, he.Status, he.Payload())
		} else {
			writeJSONResponse(w, http.StatusBadRequest, map[string]any{"error_code": "invalid_json", "message": "환경 등록 본문이 올바르지 않아요"})
		}
		return
	}
	result, err := s.cfg.Store.RegisterEnvironment(body.Name, body.HostLabel, body.ClientLabel, now)
	if err != nil {
		if he, ok := store.AsHubError(err); ok {
			writeJSONResponse(w, he.Status, he.Payload())
			return
		}
		writeJSONResponse(w, http.StatusInternalServerError, map[string]any{"error_code": "internal_error", "message": "환경 등록을 마치지 못했어요"})
		return
	}
	writeJSONResponse(w, http.StatusCreated, result)
}

func (s *Server) environmentRequestPrincipal(r *http.Request, now time.Time) (*store.Principal, error) {
	token := bearerToken(r.Header)
	if token == "" {
		return nil, store.Unauthorized("Bearer token이 필요해요")
	}
	return s.cfg.Store.AuthenticateRequest(token, r.Header.Get("X-Hub-Project"), r.Header.Get("X-Hub-Callsign"), &now, r.Header.Get("X-Hub-Client"))
}

func (s *Server) handleEnvironmentPairingCreate(w http.ResponseWriter, r *http.Request) {
	s.writeHubHeaders(w)
	w.Header().Set("Cache-Control", "no-store")
	now := s.cfg.Clock().UTC().Truncate(time.Second)
	p, err := s.environmentRequestPrincipal(r, now)
	if err != nil {
		writeEnvironmentError(w, err)
		return
	}
	var body struct {
		Callsign string `json:"callsign"`
		TTLS     int    `json:"ttl_s"`
	}
	if err := decodeEnvironmentBody(w, r, 4096, &body); err != nil {
		writeEnvironmentError(w, err)
		return
	}
	ctx := store.Ctx{Now: now, Via: "environment_pairing", Principal: p}
	result, err := s.cfg.Store.CreateEnvironmentPairing(ctx, body.Callsign, body.TTLS)
	if err != nil {
		writeEnvironmentError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusCreated, result)
}

func (s *Server) handleEnvironmentPair(w http.ResponseWriter, r *http.Request) {
	s.writeHubHeaders(w)
	w.Header().Set("Cache-Control", "no-store")
	now := s.cfg.Clock().UTC().Truncate(time.Second)
	p, err := s.environmentRequestPrincipal(r, now)
	if err != nil {
		writeEnvironmentError(w, err)
		return
	}
	var body struct {
		Code string `json:"code"`
	}
	if err := decodeEnvironmentBody(w, r, 4096, &body); err != nil {
		writeEnvironmentError(w, err)
		return
	}
	ctx := store.Ctx{Now: now, Via: "environment_pair", Principal: p}
	result, err := s.cfg.Store.PairEnvironment(ctx, body.Code)
	if err != nil {
		writeEnvironmentError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusOK, result)
}

func writeEnvironmentError(w http.ResponseWriter, err error) {
	if he, ok := store.AsHubError(err); ok {
		writeJSONResponse(w, he.Status, he.Payload())
		return
	}
	message := strings.TrimSpace(err.Error())
	if message == "" {
		message = "요청을 처리하지 못했어요"
	}
	writeJSONResponse(w, http.StatusInternalServerError, map[string]any{"error_code": "internal_error", "message": message})
}
