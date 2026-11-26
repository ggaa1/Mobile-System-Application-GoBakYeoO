스마트 분리수거 도우미 - Round 6 웹 연결

파일
- app.py: FastAPI API 서버. /workspace/round6의 로컬 모델을 로드합니다.
- web/index.html: 기존 대시보드 테마를 살린 텍스트 입력 웹 화면.
- requirements.txt: 웹 서버용 패키지.

실행방법

6차 학습 모델을 round6 폴더에 넣은 후 (양자화 이전 모델)

docker 실행

powershell 실행
-> cd C:\폴더 주소
-> docker build -t recycle-chat . (최초 실행 시에만)
-> wsl --shutdown    
-> docker run --rm --gpus all -p 8000:8000 -v "폴더 주소" recycle-chat 
