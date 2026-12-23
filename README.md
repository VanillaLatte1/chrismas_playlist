# Music Room — 따라 부르는 플레이리스트

음원과 LRC 가사를 함께 재생하는 웹 도구입니다. **공개 저장소에는 행사 음원·가사·표지가 포함되지 않습니다.** 실행하면 빈 플레이리스트에서 시작하며, 직접 준비한 파일을 추가할 수 있습니다.

## 시작하기

Node.js 22 이상을 설치한 뒤 실행합니다. 라디오 자체는 별도 npm 설치가 필요하지 않습니다.

```powershell
git clone https://github.com/VanillaLatte1/chrismas_playlist.git
cd chrismas_playlist
node serve.mjs
```

브라우저에서 http://127.0.0.1:8000 을 엽니다. 왼쪽 위 브랜드를 빠르게 세 번 누르면 관리자 옵션이 열립니다. **노래 설정 → 완성된 음원·LRC 직접 추가**에서 제목·가수·음원과 선택 사항인 LRC를 등록합니다.

- 로컬 실행: 추가한 자료는 `user-songs/`에 저장됩니다. 폴더를 옮길 때 함께 옮겨 주세요.
- 정적 웹사이트: 추가한 자료는 현재 브라우저의 IndexedDB에 저장됩니다. 다른 PC와 자동 공유되지 않으며 사이트 데이터를 지우면 사라집니다.
- MP3, WAV, M4A, OGG, FLAC, AAC, WEBM을 지원합니다. 실제 재생 가능 여부는 브라우저 코덱 지원에 따라 달라집니다.

## 기능

- 이전·현재·다음 가사 3줄 표시, 작은 음표와 함께 표시하는 전주·간주
- 곡별 가사 리드 −3~3초 설정, 기본 0.5초 먼저 표시
- 전체화면, 이전·다음 곡, 재생 위치 이동, 정지
- 한 곡씩 재생 또는 전체 재생
- 드래그와 키보드로 플레이리스트 순서 변경
- 크리스마스·카페·밤·숲·미니멀 분위기와 각 분위기의 색상
- 서체 선택, 크리스마스 눈 효과, 화면 크기에 맞는 레이아웃
- 로컬 싱크노트에서 LRC 생성·검토·저장 및 연결된 곡 편집
- 정적 웹사이트에서도 줄별 가사 시작 시간 편집, 브라우저 저장 및 LRC 내려받기

가사 리드는 **화면 표시만** 앞당깁니다. 음원의 재생 위치나 저장된 LRC 시간은 바꾸지 않습니다. 같은 행사 ID와 revision에서는 사용자가 바꾼 설정을 기억하며, 행사 자료의 revision을 바꾸면 준비된 기본 설정으로 시작합니다.

### 웹에서 가사 싱크 편집

**노래 설정 → 조절할 곡 → 선택한 곡 싱크 편집**에서 음원을 들으며 줄별 시작 시간을 입력하거나 0.1초씩 조절합니다. 선택한 줄에 현재 재생 시간을 적용할 수도 있습니다. 저장하면 라디오에 바로 반영되고 새로고침 후에도 유지됩니다. 기존 가사가 있는 곡만 편집할 수 있으며 새 음원 자동 분석은 로컬 싱크노트가 필요합니다.

웹에서 저장한 수정은 현재 브라우저에만 적용됩니다. 공개 사이트의 원본과 다른 사람의 재생 화면은 바뀌지 않습니다. **LRC 내려받기**로 별도 보관할 수 있고, **원본으로 복원**하면 이 브라우저의 해당 곡 수정만 지웁니다. 사이트 데이터를 지우거나 행사 revision·원본 가사·음원이 바뀌면 기존 수정은 적용되지 않습니다. 곡별 가사 리드 오프셋은 편집한 시간에 별도로 적용됩니다.

## 행사 자료를 미리 묶기

도구 코드와 자료를 분리합니다. 비공개 자료 저장소에는 `event.json`, 음원, LRC, 표지, 선택적인 편집 결과를 넣습니다. 형식은 [행사 자료 안내](docs/event-assets.md)를 참고하세요.

```powershell
$env:RADIO_EVENT_ASSETS='C:\events\my-event'
node serve.mjs
```

행사 자료에 저장한 순서·리드·테마·서체·재생 방식이 기본값으로 적용됩니다. 브라우저에서 변경한 설정이나 로컬에서 추가한 곡이 비공개 저장소로 자동 업로드되지는 않습니다.

## GitHub Pages 수동 배포

이 저장소의 `Deploy event to GitHub Pages` 워크플로는 **Actions → Run workflow**로만 실행됩니다. 코드 또는 행사 자료를 push하는 것만으로 행사 사이트가 바뀌지 않습니다.

저장소 설정에 다음 값을 준비합니다.

| 종류 | 이름 | 값 |
| --- | --- | --- |
| Actions variable | `EVENT_ASSETS_REPOSITORY` | 비공개 자료 저장소의 `소유자/이름` |
| Actions variable | `EVENT_ASSETS_REF` | 사용할 행사 자료 커밋 SHA |
| Actions secret | `EVENT_ASSETS_SSH_KEY` | 비공개 자료 저장소 읽기 전용 Deploy key의 개인 키 |

Pages Source는 **GitHub Actions**로 설정합니다. 비공개 자료 저장소에 공개 키를 등록할 때 쓰기 권한을 허용하지 않습니다. 워크플로는 두 저장소를 합쳐 재생 파일만 배포하고, 원본 분석 JSON과 로컬 서버는 제외합니다.

**비공개 저장소와 공개 사이트는 별개입니다. Pages에 배포된 음원·가사는 URL로 접근할 수 있습니다.** 공개 가능한 자료만 배포하세요. 이 도구가 음원·가사 재배포 권리를 제공하지 않습니다.

## 정적 파일 및 오프라인 실행 파일

```powershell
# 빈 도구 내보내기
node scripts/export-site.mjs dist/site
# 행사 자료를 포함해 내보내기 — 기존 출력 폴더를 덮어쓰지 않습니다.
node scripts/export-site.mjs dist/event-site C:\events\my-event
# Windows 휴대용 ZIP — Node 실행 환경 포함
$env:RADIO_EVENT_ASSETS='C:\events\my-event'
powershell -ExecutionPolicy Bypass -File portable/build.ps1
```

ZIP 전체를 압축 해제한 뒤 `Christmas Radio.exe`를 실행합니다. 준비된 음원·LRC·서체는 인터넷 없이 재생됩니다. 트레이 메뉴에서 라디오를 종료하면 재생 서버도 종료됩니다. 원곡 링크와 새로운 음원 분석은 인터넷 또는 별도 분석 환경이 필요합니다.

## LRC 생성기

[lrc-generator/README.md](lrc-generator/README.md)에 Python 설치와 실행 방법이 있습니다. GitHub Pages는 정적 호스팅이므로 Python 분석기를 실행하지 않습니다. 로컬에서 분석하고 검토한 자료를 행사 자료 저장소에 반영한 뒤 원하는 시점에 수동 배포합니다.

## 개발 및 검증

```powershell
node --test tests/*.test.mjs
```

테스트는 합성 음원 헤더와 샘플 가사를 사용하므로 행사 자료 없이 실행할 수 있습니다. Python 생성기 테스트는 해당 안내를 참고하세요. `event.json`, 음원, 사용자 곡, 생성기 결과, 비밀 키는 공개 Git 추적 대상에서 제외합니다.

## 폴더 구성

| 경로 | 역할 |
| --- | --- |
| `index.html`, `*-settings.js`, `admin-tabs.js` | 재생 화면과 관리자 UI |
| `catalog.mjs`, `playlist-data.js` | 행사 자료 검증, 재생 목록 전달 |
| `serve.mjs`, `song-library*`, `syncnote*` | 로컬 서버와 곡 저장·편집 연결 |
| `scripts/export-site.mjs` | 재생 전용 정적 사이트 생성 |
| `portable/` | Windows 휴대용 실행 파일 빌드 |
| `lrc-generator/` | 싱크노트 Python 도구 |
| `fonts/` | 서체와 동봉된 라이선스 |

서체별 라이선스는 각 파일을 확인하세요. 공개 코드와 별개로 준비한 음원·가사·표지에는 각각의 권리가 적용됩니다.
