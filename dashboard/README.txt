스마트 분리수거 웹 대시보드 (Orange Pi 연동형)

구성
- app.py: Orange Pi 이벤트 수신 API 및 WebSocket 브로드캐스트
- web/index.html: 시연용 대시보드
- requirements.txt: 웹 서버 실행에 필요한 최소 패키지
- Dockerfile: 경량 웹 서버 이미지 빌드

이 프로젝트는 LLM을 직접 실행하지 않습니다.
RKLLM 모델과 STT/TTS는 Orange Pi에서 실행하며, Orange Pi가 결과를 POST /api/ingest 로 전송합니다.

로컬 실행
1. pip install -r requirements.txt
2. python -m uvicorn app:app --host 0.0.0.0 --port 8000
3. 브라우저에서 http://localhost:8000 접속

Docker 실행
1. docker build -t recycle-web .
2. docker run --rm -p 8000:8000 recycle-web

주요 API
- GET /api/health
- GET /api/state
- POST /api/ingest
- WS /ws

선택적 API 인증
ORANGE_PI_API_TOKEN 환경변수를 설정하면 Orange Pi 요청에 X-API-Key 헤더가 필요합니다.
