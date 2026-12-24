# 싱크노트 — 유튜브·로컬 음원 LRC 생성기

라디오 관리자 옵션 → **노래 설정 → 싱크노트로 곡 추가**에서 이 화면을 열 수 있습니다. 분석·검토 후 **검토 완료 · 라디오에 저장**을 누르면 자동 등록됩니다. 연결된 곡은 이후 가사 줄 수정이나 전체 편집에서 저장할 때 라디오에도 자동 반영됩니다. 기존 곡은 라디오에서 곡 선택 → **선택한 곡 싱크 편집**을 사용합니다. 미확정 줄이 있으면 첫 등록을 막으며, 반영 실패 시 저장한 수정본을 보존하고 오류를 표시합니다.

저장한 분석 결과를 선택하면 **음원 및 가사 입력**에도 해당 곡의 URL, 곡 정보와 현재 가사가 표시됩니다. **저장된 음원**을 그대로 사용하거나 URL·새 로컬 파일로 바꿔 **재분석 · 새 결과로 저장**할 수 있습니다. 재분석은 기존 검토본을 덮어쓰지 않습니다. 로컬 업로드 창은 비어 있어도 저장된 음원을 선택하면 다시 업로드할 필요가 없습니다.

**원본 가사** 입력란에서 가사를 추가·삭제·수정하면 하단 오른쪽의 **가사 수정** 버튼이 활성화됩니다. 버튼은 **재분석 · 새 결과로 저장** 왼쪽에 있습니다. 재분석 없이 변경 사항을 저장하며, 남아 있는 기존 줄과 문구만 수정한 줄의 시간·확정·제외 상태 및 전체 offset을 유지합니다. 새 줄은 미확정으로 저장되므로 가사 싱크 검토에서 시작 시간을 지정하세요. 삭제한 줄은 현재 가사와 LRC에서 빠지고 변경 이력에는 남습니다. 변경을 되돌리거나 저장하면 버튼이 다시 비활성화됩니다.

휴대용 라디오의 분석 환경을 새 PC에 설치할 때는 이 파일이 있는 `app/syncnote` 폴더에서 아래 설치 절차를 진행하세요. `.venv`와 FFmpeg가 준비되면 라디오에서 자동으로 실행합니다. 이미 설치한 환경은 `SYNCNOTE_PYTHON` 또는 `LRC_PYTHON`에 Python 실행 파일 경로를 지정해 사용할 수 있습니다. 라디오 등록 파일은 별도의 `user-songs`에 보관하며, `.radio`는 저장 결과와 라디오 사이의 연결 정보이므로 캐시처럼 지우지 마세요.

Python 3.11/3.12로 음원의 단어 시작 시간과 사용자가 입력한 **원본 가사**를 연결합니다. CLI와 Streamlit은 같은 분석 파이프라인을 사용합니다. 기본 모델은 `large-v3`, 언어는 한국어입니다. **누락·반복 가사 자동 재검토가 기본으로 켜져 있습니다.**

자동 분석은 노래의 첫 음절 시작 시간을 **추정**합니다. 합창·화음·긴 모음·반주·ASR 누락에서는 정확한 음절 경계를 보장할 수 없습니다. 신뢰도는 정확도 확률이 아닌 휴리스틱 점수이며, 실제 청취 검토가 필요합니다. 불충분한 근거를 보간해 확정하지 않습니다.



## 아키텍처와 호환성 검토

```text
YouTube URL ─ yt-dlp ─┐
로컬 MP3/M4A/WAV ────┴─ FFmpeg 44.1 kHz stereo PCM WAV
                              │
                        Demucs (선택)
                              │ vocals.wav 또는 원본
                      FFmpeg 16 kHz mono PCM WAV
                              │
                  faster-whisper + word_timestamps
                              │
              WhisperX 한국어 정렬 (별도 환경, 선택)
                실패/누락 → faster-whisper 시간 유지
                              │
  lyrics.txt ─ 한국어 정규화 ─ 문자 단위 DP ─ 줄 시작 근거·신뢰도 검사
                              │
                 미확정 줄 자동 재검토 (기본 활성화)
        구간 재인식 → 원음/보컬·앞뒤 가사 CTC → 첫 음절 교차 확인
                              │
                    검토 JSON + 확정 줄 LRC
                              │
              Streamlit 재생·수정·offset·다운로드
```

| 구성 | 고정 버전 | 선택 이유 |
|---|---|---|
| Python | 3.11 또는 3.12 | Windows/macOS wheel 사용 |
| faster-whisper | 1.2.1 | 한국어, 단어 타임스탬프, CPU int8/CUDA |
| CTranslate2 | 4.6.0 | Windows, Apple Silicon, Intel Mac wheel 확인 |
| setuptools | 80.9.0 | CTranslate2의 `pkg_resources` 사용과 호환. 최신 버전에서 실제 오류 확인 |
| PyAV | 16.0.1 | faster-whisper가 사용하는 `av.open(metadata_errors=...)` 지원. 19.x에서 실제 오류 확인 |
| Demucs | 4.1.0 / Intel Mac 4.0.1 | 4.1의 sphn은 Intel Mac wheel이 없어 Intel에서는 torchaudio 2.2.2 기반 4.0.1 사용 |
| PyTorch | 2.8.0 / Intel Mac 2.2.2 | Intel Mac은 별도 환경 마커 적용 |
| NumPy | 2.2.6 / Intel Mac 1.26.4 | Intel Mac의 구형 PyTorch ABI 고려 |
| Streamlit | 1.68.0 | 로컬 재생·편집·다운로드 |
| yt-dlp | 2026.12.6 | 확인 시점의 YouTube 추출기. `[default]`로 EJS 포함 |
| WhisperX (선택) | 3.8.6 | PyTorch/torchaudio 2.8 + transformers 4.57.3, 별도 venv |

WhisperX는 torchaudio·torchcodec·pyannote 등 추가 의존성이 큽니다. 기본 환경의 작동을 유지하도록 **별도 Python 프로세스/가상환경**에서 정렬만 수행합니다. 설치된 WhisperX의 `DEFAULT_ALIGN_MODELS_HF`/`DEFAULT_ALIGN_MODELS_TORCH`를 실행 시 확인하며, 한국어 기본 모델은 `kresnik/wav2vec2-large-xlsr-korean`입니다. 모델 다운로드, 라이브러리 로딩, 정렬 누락/유효성 검사 실패는 JSON의 `transcript.whisperx.reason`에 기록하고 원래 단어 시간을 유지합니다. 미정렬 단어를 임의 보간하지 않습니다.

faster-whisper의 CTranslate2는 MPS 장치를 사용하지 않습니다. **Apple Silicon에서는 CPU int8**, Demucs/WhisperX도 CPU로 동작하도록 구성했습니다. CUDA 자동 감지는 NVIDIA 장치 기준이며 AMD 그래픽은 CPU를 사용합니다. 장치가 감지되어도 CUDA 라이브러리가 불완전할 수 있으므로 `doctor`와 실제 모델 실행은 별도 검증입니다.

근거: [faster-whisper 공식 문서](https://github.com/SYSTRAN/faster-whisper), [Demucs 4.1 배포](https://pypi.org/project/demucs/4.1.0/), [WhisperX 의존성](https://github.com/m-bain/whisperX/blob/main/pyproject.toml), [한국어 정렬 모델 목록](https://github.com/m-bain/whisperX/blob/main/whisperx/alignment.py), [yt-dlp 의존성](https://github.com/yt-dlp/yt-dlp#dependencies).

## Windows에서 더블클릭 실행

이 폴더의 **`start-lrc.bat`**를 더블클릭하면 LRC 생성기를 실행하고 `http://127.0.0.1:8501/`을 엽니다. 이미 같은 생성기가 실행 중이면 서버를 추가로 실행하지 않고 화면만 엽니다. 새로 실행된 콘솔 창은 사용 중 열어 두고, 종료하려면 해당 창에서 `Ctrl+C`를 누르세요.

이 폴더의 `.venv`를 우선 사용하며, 현재 PC에서는 기존 작업 폴더의 `work/.venv`도 자동으로 찾습니다. 별도 WhisperX 가상환경도 같은 순서로 찾습니다. 다른 PC에서 가상환경을 찾지 못하면 아래 설치 절차를 진행하세요. 필요한 경우 `LRC_PYTHON` 환경 변수로 가상환경의 `python.exe`를 지정할 수 있습니다. BAT는 라디오를 실행하거나 수정하지 않습니다.

## Windows 설치 (PowerShell)

Python 3.11 또는 3.12, [FFmpeg](https://ffmpeg.org/download.html), Node.js 또는 Deno를 설치하고 VS Code에서 이 폴더를 엽니다. FFmpeg는 Python 패키지가 아니라 실행 파일이 필요하며 `ffmpeg.exe`와 `ffprobe.exe`가 있는 `bin` 폴더를 PATH에 추가합니다. YouTube EJS 실행에는 Node.js 22 이상 또는 Deno 2 이상을 권장합니다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
ffmpeg -version
ffprobe -version
node --version
.\.venv\Scripts\python.exe main.py doctor
```

가상환경 활성화 없이 위처럼 Python 경로를 지정하면 PowerShell 실행 정책 변경이 필요 없습니다. VS Code의 `Python: Select Interpreter`에서 `.venv\Scripts\python.exe`를 선택합니다. 개발용 pytest/ruff가 필요 없으면 `requirements.txt`만 설치해도 됩니다.

`requirements-lock-windows-py312.txt`는 실제 검증한 Windows Python 3.12 환경의 전이 의존성 전체 스냅샷입니다. 동일 환경 재현에 사용할 수 있으며 macOS에는 공통 `requirements.txt`를 사용하세요.

## macOS 설치 (Apple Silicon / Intel)

Homebrew를 사용하는 예입니다. 이 버전 구성의 wheel 기준 Apple Silicon은 macOS 14 이상, Intel은 macOS 11 이상을 대상으로 합니다. Python 3.12 실행 파일을 사용하고, Apple Silicon에서는 Rosetta가 아닌 arm64 Python을 권장합니다.

```bash
brew install python@3.12 ffmpeg node
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pip check
python main.py doctor
```


## NVIDIA CUDA (선택)

CPU 실행은 별도 CUDA 설치 없이 가능합니다. GPU를 사용하려면 드라이버와 CUDA 12용 cuBLAS/cuDNN 9가 필요합니다. PyTorch용 CUDA wheel과 CTranslate2의 CUDA 런타임 요구사항은 별개입니다. NVIDIA 공식 설치 문서에 따라 라이브러리를 설치하고 DLL 경로를 PATH에 추가하세요.

Windows에서 torch CUDA wheel 설치 예:

```powershell
.\.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe main.py doctor
.\.venv\Scripts\python.exe main.py generate --audio song.wav --lyrics lyrics.txt --device cuda
```

기본 `--device auto`는 CTranslate2 장치를 탐지합니다. CUDA 초기화에 실패하면 오류와 CPU 실행 방법을 안내합니다. 명시적 `--device cuda`를 조용히 다른 장치로 바꾸지 않습니다. GPU 메모리 부족 시 `--compute-type int8_float16`, 더 작은 `--model small`, `--device cpu`, `--no-separate`를 선택할 수 있습니다.

## CLI 실행

가상환경을 활성화했으면 `python`, 아니라면 위 OS별 `.venv` 실행 파일 경로를 사용합니다. 다운로드 권한이 있는 음원을 입력하세요.

```bash
# 기본: large-v3, 보컬 분리 활성화, WhisperX 가능할 때 사용
python main.py generate --url "https://www.youtube.com/watch?v=VIDEO_ID" --lyrics lyrics.txt

# CPU에서 빠르게 전체 동작 확인
python main.py generate --url "https://www.youtube.com/watch?v=VIDEO_ID" --lyrics lyrics.txt --model small --device cpu --no-separate

# YouTube 추출이 실패하면 로컬 파일 사용
python main.py generate --audio "song.m4a" --lyrics lyrics.txt --model large-v3 --title "곡 제목" --artist "아티스트" --album "앨범명" --name my_song

# 모든 확정 타임스탬프를 150ms 늦춤
python main.py generate --audio song.wav --lyrics lyrics.txt --offset-ms 150 --name my_song

# 빠른 1차 분석만 필요한 경우 자동 재검토 생략
python main.py generate --audio song.wav --lyrics lyrics.txt --no-auto-review

# JSON의 lines[].start(초) / accepted(true)를 검토 후 수정하고 다시 내보내기
python main.py export output/my_song.json --offset-ms -100 --name my_song_reviewed

python main.py generate --help
```

입력 경로/URL을 생략하고 대화형 터미널에서 `generate`를 실행하면 입력 프롬프트가 나타납니다. `lyrics.txt`는 UTF-8이며 빈 줄은 제외합니다. `[후렴]` 같은 섹션 표시는 가사로 처리되므로 넣지 마세요. 실제 부르는 후렴은 반복 횟수만큼 순서대로 기입하세요. 정규화는 비교에만 적용하며 출력은 사용자 가사를 유지합니다.

기본 가사 파일에는 이 개발 요청에서 제공된 24줄 가사가 들어 있습니다. 앨범·아티스트를 추측해 채우지 않습니다. YouTube 메타데이터가 비어 있으면 CLI 또는 UI에서 직접 지정하세요.

## WhisperX 선택 설치

Windows/Apple Silicon에서만 별도 환경 설치를 안내합니다. 기본 프로그램에는 필요하지 않습니다. CPU에서는 한국어 wav2vec2 모델이 추가 메모리를 사용합니다.

```powershell
# Windows
py -3.12 -m venv .venv-whisperx
.\.venv-whisperx\Scripts\python.exe -m pip install --upgrade pip
.\.venv-whisperx\Scripts\python.exe -m pip install -r requirements-whisperx.txt
.\.venv-whisperx\Scripts\python.exe -m pip check
```

```bash
# Apple Silicon
python3.12 -m venv .venv-whisperx
.venv-whisperx/bin/python -m pip install --upgrade pip
.venv-whisperx/bin/python -m pip install -r requirements-whisperx.txt
.venv-whisperx/bin/python -m pip check
```

프로젝트 바로 아래 `.venv-whisperx`는 자동 탐색합니다. 다른 경로면 `--whisperx-python "/path/to/python"`, UI의 Python 경로, 또는 `WHISPERX_PYTHON` 환경변수를 지정합니다. `--no-whisperx`는 정렬 시도를 끕니다. 별도 환경 없이 실행하면 fallback 사유를 기록하고 계속 진행합니다.

## Streamlit

```bash
python -m streamlit run app.py --server.address 127.0.0.1
```

브라우저에서 `http://localhost:8501`을 엽니다. 상단에 **음원 및 가사 입력 / 가사 싱크 검토 / 전체 가사·곡 정보 편집 / 음원 추출** 탭이 있습니다. 왼쪽 **저장한 분석 결과**는 곡 목록이며, 제목을 누르면 바로 해당 곡을 불러오고 싱크 검토 탭을 엽니다. 선택한 곡은 배경으로 강조됩니다.

**음원 추출**에서 로컬 오디오 또는 동영상 파일을 선택합니다. Windows 로컬 실행 시 **PC에서 직접 열기**를 이용하면 200MB가 넘는 원본도 업로드 없이 열 수 있습니다. 슬라이더 양 끝을 움직이거나 시작과 끝을 `01:20:05.500` 또는 `03:15`처럼 입력합니다. **구간 미리 듣기**는 20초 이하인 구간 전체를, 더 긴 구간은 앞뒤 10초씩을 준비합니다. **전체 구간**을 누르면 원래 길이로 돌아갑니다.

**음원 추출**을 누르면 가사 분석 없이 `output/clips`에 MP3(128kbps) 또는 WAV(44.1kHz, 16비트 스테레오)를 새 파일로 저장합니다. 128MB 이하인 결과는 브라우저에서도 다운로드할 수 있습니다. 원본과 기존 가사 분석 결과는 바뀌지 않습니다.

**싱크노트**는 사이드바 상단, 접기 버튼 왼쪽에 표시됩니다. 그 아래 **새 노래 추가**를 누르면 빈 음원·가사 입력 화면이 열립니다. 입력 중이던 URL·업로드·가사는 초기화되고 앞서 분석에 사용한 모델 설정은 유지됩니다. 기존에 저장한 곡과 타임스탬프는 그대로 남으며, 새 분석은 별도 곡으로 저장됩니다.

공통 서체는 **부산단디고딕**입니다. `static/fonts/`의 Medium·Bold 파일을 `.streamlit/config.toml`에서 불러와 본문·사이드바·입력·가사·편집 표에 적용합니다. 외부 폰트 서버나 PC의 폰트 설치가 필요하지 않습니다. 상단 로고는 사용자가 선택한 첫 번째 생성 시안인 `static/syncnote-logo-first.png`를 사용하며 사이드바를 접어도 표시됩니다.

1. URL 또는 로컬 파일을 선택하고 원본 가사/UTF-8 파일을 입력합니다.
2. **누락·반복 가사 자동 재검토**를 켠 채 **음원 분석 시작**을 누릅니다. 1차 분석에서 보류된 줄은 구간 재인식·첫 음절 재정렬까지 진행한 뒤 결과를 표시합니다. CPU에서는 추가로 수분이 걸릴 수 있으며, 진행률과 현재 단계가 표시됩니다.
3. **음원과 가사 함께 보기**에서 재생하면 현재 가사가 크게 표시되고 전체 가사 목록에서 강조됩니다. 가사 클릭은 해당 시작 시간으로 이동하고 재생합니다. **현재 가사 1초 전**, **이전/다음 가사**, **0.75배속**으로 시작점을 확인하세요. 가사 목록에는 화면 높이에 맞춘 내부 스크롤이 있으며, 자동 따라가기와 줄별 수정도 목록 안에서만 위치를 조정합니다. 목록 끝에서는 페이지 스크롤로 이어지고, 전체 가사·곡 정보 편집 탭의 표는 모든 행을 펼쳐 표시합니다. 가사 목록을 내려도 재생 컨트롤은 위에 유지됩니다. 휠이나 터치로 직접 스크롤하면 자동 따라가기가 꺼지며, **현재 가사 자동 스크롤**을 다시 체크하면 재개합니다.
4. 여러 줄을 검토하려면 **일괄 기록 시작**을 누릅니다. 화면에 크게 표시된 가사의 첫 음절에 **Space**를 누르면 시작 시간이 기록되고 다음 미확정 줄로 넘어갑니다. 확정한 줄과 의도적으로 제외한 줄은 유지됩니다. 일시정지 중 Space는 재생만 시작하므로, 첫 음절에서 다시 누르세요.
5. **Backspace / 마지막 입력 취소**는 마지막 기록만 취소하고 그 지점 2초 전에서 일시정지합니다. 목록의 미확정·기록한 줄을 클릭하면 원하는 줄을 다시 선택할 수 있습니다. **Esc**는 일시정지, **확인 구간부터 재생**은 선택한 줄 앞의 확정 가사부터 재생, **이 줄은 나중에**는 해당 줄을 미확정으로 남깁니다.
6. **기록 N줄 일괄 저장**을 누르면 기록한 줄만 LRC/JSON에 반영됩니다. 전부 기록하기 전에도 저장할 수 있습니다. 라디오에 연결된 곡은 라디오에서 다시 선택하면 현재 검토 수를 읽으며, 미확정 줄이 없어지면 가사를 표시합니다.
7. **음원과 가사 함께 보기**에서 수정할 가사 옆 **수정**을 누르세요. 같은 줄 아래에 열리는 입력란에 `02:36.07`처럼 LRC 시작 시간을 입력하고 **저장**하면 됩니다. **현재 재생 시간**을 누르면 플레이어의 현재 위치를 가져옵니다. **취소**는 아직 저장하지 않은 입력을 버리고 닫습니다. 확정된 줄도 수정 가능하며 다른 줄의 시간·가사는 유지됩니다. 저장할 때 화면을 다시 불러오지 않으며 재생 위치·속도·스크롤과 수정 입력란을 유지합니다. 저장 결과는 해당 입력란에 표시되고 JSON/LRC와 다운로드 내용에 바로 반영됩니다. 잘못된 시간·순서, 다른 화면에서 변경되거나 보관 폴더로 이동된 결과는 저장을 차단하며 입력을 유지합니다. 일괄 탭 기록이 남아 있으면 먼저 그 기록을 저장한 후 줄을 수정하세요.
8. 곡 정보·전체 offset이나 여러 줄을 편집하려면 **전체 가사·곡 정보 편집** 탭에서 표의 **시작(초)**과 **LRC에 포함**을 바꾼 다음 **수정 적용 및 파일 저장**을 누르세요. `참고 후보`는 자동 확정되지 않습니다. 미확정 가사가 없으면 일괄 탭 기록 패널도 숨깁니다.


싱크 검토 탭에서 다른 메뉴 탭으로 이동하면 재생은 멈추며, 다시 돌아오면 기존 재생 위치와 미저장 줄 수정 내용을 복원합니다. 입력 폼은 탭을 오가도 유지됩니다.

자동 재검토의 최초 미확정·자동 복구·현재 검토·제외 수는 **자동 재검토 결과** 카드에 표시됩니다. 처리 방식 안내는 같은 브라우저 세션에서 곡과 안내 내용이 같으면 한 번만 우측 하단 토스트로 보여줍니다(10초). 분석 완료와 수정 저장 완료는 짧은 토스트로 알립니다(4초). 입력 오류·저장 실패 등 조치가 필요한 오류는 화면에 남습니다.

탭 기록 중에는 Python을 다시 실행하지 않아 재생이 이어집니다. 미저장 기록과 되돌리기 이력은 같은 브라우저 탭에 임시 보관되어 같은 결과를 다시 불러와도 복원됩니다. 탭을 닫기 전에는 일괄 저장하세요. 기록은 곡·가사·저장된 시간표·offset에 연결되며 다른 결과에 적용되지 않습니다. 앞뒤 확정 시간과 순서가 충돌하거나 다른 화면에서 파일이 바뀐 경우 저장을 막고 기존 파일을 보존합니다. 키보드 단축키는 플레이어에 포커스가 있고 기록 모드일 때만 작동하며 입력란·버튼의 기본 키 동작을 가로채지 않습니다.

저장 결과의 임시 음원 캐시가 지워졌더라도, 라디오의 `audio/` 폴더에 SHA-256이 동일한 원음이 있으면 재생에 사용합니다. 제목이나 비슷한 길이만으로 다른 음원을 연결하지 않으며, 저장된 가사 시간과 분석 결과는 변경하지 않습니다.

일괄 저장 통신은 Streamlit v2의 일회성 트리거를 사용합니다. [Streamlit state/trigger 문서](https://docs.streamlit.io/develop/concepts/custom-components/components-v2/state-and-triggers)

낮은 신뢰도·미정렬 행은 기본 LRC에서 제외되고 JSON에는 모두 유지됩니다. 시간이 없는 행을 포함하거나, 시간 역전/중복(0.01초 단위), 음원 밖 시간, 음수가 되는 offset은 저장 전에 차단합니다. 가사 문구는 편집 표에서 변경할 수 없습니다. 브라우저 세션을 닫기 전 수정본 JSON을 저장하세요. 다음 실행 시 사이드바에서 **곡 제목을 클릭**해 검토를 이어가거나 CLI `export`로 다시 내보낼 수 있습니다.

플레이어는 LRC와 같은 0.01초 반올림·저장된 offset을 사용합니다. 첫 가사 전에는 전주 표시, 마지막에는 재생 완료를 표시합니다. LRC에는 종료 시간이 없으므로 각 가사는 다음 줄 시작까지 유지됩니다. 미확정 행은 목록에 남지만 재생 시간에 연결하지 않습니다. 표·offset 수정은 **수정 적용 및 파일 저장** 후 플레이어에 반영됩니다. 음원은 원본 PCM WAV를 브라우저로 전달하며 별도 압축으로 인한 시간 이동이 없습니다. 재생 중 가사 갱신은 브라우저 안에서 처리하므로 Python 재실행이 발생하지 않습니다.

## 시간과 offset 정의

```lrc
[ti:곡 제목]
[ar:아티스트]
[al:앨범명]
[offset:0]

[00:15.32]첫 번째 가사
```

UTF-8, `[mm:ss.xx]`, 반올림 시 59.999초는 `[01:00.00]`입니다. 반복 행은 별도의 시간으로 기록됩니다. `--offset-ms +150`은 가사를 **150ms 늦춥니다**. 플레이어별 offset 해석 차이와 이중 적용을 피하도록 **출력 타임스탬프에 보정값을 적용하고 `[offset:0]`을 유지**합니다. JSON은 원래 `start`, 보정 후 `effective_start`, `export.offset_ms`를 별도 보관하므로 같은 파일을 반복 출력해도 누적되지 않습니다. offset은 재출력 시 원하는 값을 다시 지정하세요.

## 정렬 알고리즘과 검토 기준

Unicode NFC, 대소문자, 공백/문장부호 정규화 후 전체 원본 가사와 ASR 문자열을 semi-global DP로 정렬합니다. 참조 가사는 순서를 지키며, 인식 문자와 단어를 뒤로 재사용하지 않습니다. 문자 일치 +3, 치환 -2, 가사 누락 -1.5, 인식 삽입 -0.7이며 인식의 앞뒤 잡음은 자유롭게 건너뜁니다. 인식 가사를 출력에 삽입하지 않습니다.

줄별 신뢰도 = 정확히 일치한 문자 비율 × 0.45 + 문자열 유사도 × 0.35 + ASR/정렬 점수 평균 × 0.20. 기본 기준 0.82 외에 첫 1~2문자의 연결 근거, 단어 시작 위치, 낮은 ASR 점수, 긴 내부 시간 간격, 반복 구간의 모호성, 시간 순서를 별도로 검사합니다. 점수를 높여도 첫 음절 근거가 없으면 자동 확정하지 않습니다. 단어 중간에서 시작하는 가사는 문자별 관측 시간 없이는 균등 보간하지 않습니다.

동일 후렴이 일부 인식되지 않으면 남은 후렴의 순서를 하나로 확신할 수 없으므로 보수적으로 검토 처리합니다. JSON `issues`에 `missing_onset`, `word_boundary`, `ambiguous_repeat`, `large_gap`, `low_confidence`, `no_match` 등의 사유가 남습니다. 이 보수성 때문에 잘 들리는 가사도 검토 대상으로 남을 수 있습니다. DP 메모리 보호를 위해 3천만 셀을 넘는 입력은 곡 단위 분할을 안내합니다.

### 자동 재검토

1. 미인식·낮은 일치도 구간을 주변 가사의 관측 시간으로 찾고, 앞뒤 문맥을 포함한 짧은 음원으로 재인식합니다. 원문을 ASR 프롬프트로 강요하지 않습니다.
2. 원음과 분리 보컬의 인식 결과를 각각 전체 가사 순서에 다시 정렬합니다. 이미 매칭된 단어를 보존하며 반복 구간의 단어를 재사용하지 않습니다.
3. WhisperX가 가능하면 원문과 앞 행을 함께 CTC 정렬하고, 첫 음절 후보 주변의 좁은 창으로 다시 확인합니다. 후보가 서로 다르면 더 좁은 창으로 대조하여 앞 가사의 마지막 음절에 잘못 걸린 후보와 길게 끈 첫 음절을 구분합니다.
4. 복수 음원/분석 창의 일치, 인식 가사와 원문의 유사도, 보컬 시작·지속 신호를 확인한 줄만 자동 포함합니다. 파형만으로 가사 시간을 만들어내거나 일정한 간격으로 보간하지 않습니다.
5. WhisperX가 없거나 실패하면 구간별 faster-whisper 결과의 시간 일치와 보컬 시작 신호로 보수적으로 대체합니다. 근거가 부족하면 계속 검토 대상으로 남기고 사유를 표시합니다.

화면에 최초 미확정 줄 수·복구 수·남은 검토 수가 표시됩니다. JSON `auto_review`와 각 행의 `review_evidence`에 근거가 남고, 최초 가사·매칭 점수·이미 포함된 줄의 시간은 유지됩니다. `status=auto_reviewed`는 프로그램의 추가 검증이며 사용자가 직접 들었다는 표시가 아닙니다. 모든 노래의 100% 자동 통과나 0.01초 정확도를 보장하지 않습니다.


## 캐시와 정리

- 원본 로컬 파일은 SHA-256 내용 해시, URL은 정규화한 영상 ID로 캐시합니다. URL의 시작 위치/재생목록 쿼리는 제거하고 전체 영상 한 곡을 분석합니다.
- 변환 WAV, 분리 WAV, ASR 결과를 단계별 저장합니다. 분석 모델·언어·장치·compute type·VAD·beam·라이브러리 버전이 바뀌면 ASR 캐시가 달라집니다. 메타데이터/offset만 수정하면 모델 추론을 다시 하지 않습니다. 원본 가사가 바뀌면 그 가사의 정밀 재검토는 새로 수행합니다.
- `temp/review/`에는 구간 ASR, 원문 CTC, 최종 재검토 결과를 저장합니다. 음원 내용·가사·모델·재검토 코드·설정이 같으면 재사용합니다. 일부 단계가 실패한 최종 결과는 캐싱하지 않아 다음 실행에서 다시 시도합니다.
- WhisperX 성공 결과만 재사용하고 실패한 정렬은 다음 실행에서 재시도합니다. 모델 환경을 업데이트한 경우 캐시를 정리한 뒤 다시 분석하세요.
- 분석과 캐시 정리는 파일 잠금으로 동시 실행을 방지합니다. JSON은 임시 파일 후 교체하며, 캐시는 단계 완료 후 기록합니다.
- 같은 URL의 업로드된 음원이 교체되었거나 캐시 손상이 의심되면 정리 후 다시 다운로드하세요.

```bash
python main.py cleanup
python main.py cleanup --include-models
```

기본 정리는 `temp` 아래 이 프로그램이 만든 분석 캐시만 삭제하며 `output`과 모델은 보존합니다. `--include-models`는 `temp/models`까지 정리합니다. Demucs/WhisperX가 사용하는 Hugging Face/PyTorch 공용 모델 캐시는 삭제하지 않습니다. 표시 파일이 없는 폴더, 링크 경로, 분석 실행 중 정리는 거부합니다.

## 오류 대응

| 증상 | 대응 |
|---|---|
| FFmpeg/ffprobe 없음 | 실행 파일을 설치하고 PATH 확인. `pip install ffmpeg`로 해결되지 않음 |
| YouTube 인증·403·추출 실패 | 권한이 있는 로컬 MP3/M4A/WAV 사용. yt-dlp/Node/Deno 업데이트 후 재검증 |
| `pkg_resources` 없음 | `python -m pip install setuptools==80.9.0` |
| `metadata_errors` 인자 오류 | `python -m pip install av==16.0.1` |
| CUDA/cuDNN DLL 오류 | CUDA 12/cuDNN 9 경로 확인 또는 `--device cpu` |
| 메모리 부족 | `small`/`base`, CPU, 보컬 분리 해제. Demucs는 7초 분할 처리 |
| 모델 다운로드 실패 | 인터넷/디스크 공간 확인. 첫 실행 이후 캐시 재사용 |
| WhisperX 설치/정렬 실패 | JSON에 이유 기록, 기본 faster-whisper 타임스탬프 유지 |
| Windows symlink 경고 | 캐시는 일반 파일로도 동작. 관리자 실행 불필요 |
| 공용 임시 폴더 pytest 접근 거부 | 프로젝트 내 새 경로로 `--basetemp temp/test-run-01` 지정 |

## 테스트와 프로젝트 구조

```bash
python -m pytest -q
python -m ruff check .
python -m pip check
node --test tests/player.test.mjs
```


```text
lrc-generator/
├── app.py / main.py / config.py
├── requirements.txt / requirements-dev.txt / requirements-whisperx.txt
├── modules/
│   ├── downloader.py / separator.py / transcriber.py
│   ├── whisperx_worker.py / aligner.py / lrc_writer.py
│   ├── reviewer.py / review_worker.py  # 자동 재검토·격리된 원문 CTC
│   ├── pipeline.py / common.py / __init__.py
│   └── player.py / player_assets/  # 현재 가사 연동 플레이어
├── tests/
├── temp/       # 자동 생성 캐시, 배포 ZIP 제외
└── output/     # LRC + JSON
```
