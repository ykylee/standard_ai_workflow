# Beta v3.16.1 — 개발 환경 관리와 페어링 (2026-12-15)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.16.0..HEAD`

## 핵심 변경

- 시스템 관리자가 등록된 개발 환경의 이름·호스트·클라이언트 정보를 수정할 수 있다. 삭제는 감사 이력을 남기는 soft-delete이며 해당 환경의 credential과 프로젝트 grant를 즉시 폐기한다. 버전 조건으로 동시 수정을 감지한다.
- 프로젝트 owner가 웹 화면에서 활성 콜사인용 일회성 환경 pairing 코드를 발급하고 복사할 수 있다. 코드는 15분 뒤 만료된다.
- 환경 관리·페어링 화면과 API의 동작을 Python·Go Hub에서 맞췄다.
- 프로젝트 콜사인 화면에서 제보된 하네스 이력을 관리할 수 있다.
- DB 판은 24 그대로다.

## 검증

_깨끗한 트리에서 branch-context 전체 게이트를 실행한 뒤 결과를 기록한다._

## Commit

| Hash | Subject |
|---|---|
| `b690bf08` | feat(hub): manage environments and issue pairing codes |
| `a7b5d7d5` | feat(hub): manage reported harness history |
| `01cdabf4` | test(hub): stabilize mobile decision bar check |

## Bidirectional link audit

_발행 파이프라인이 자동 갱신한다._
