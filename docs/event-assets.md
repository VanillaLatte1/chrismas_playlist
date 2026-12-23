# 행사 자료 형식

별도 폴더 또는 비공개 저장소에 아래처럼 준비합니다. 모든 경로는 `event.json` 기준 상대 경로이며 외부 URL과 상위 폴더 접근은 허용하지 않습니다.

```json
{
  "version": 1,
  "id": "my-event",
  "revision": "1",
  "settings": {
    "playbackMode": "single",
    "font": "busan",
    "snow": true,
    "appearance": {"family": "christmas", "palettes": {"christmas": "holly"}},
    "playlistOrder": ["sample-song"]
  },
  "tracks": [{
    "videoId": "sample-song",
    "title": "직접 준비한 곡",
    "artist": "가수",
    "audio": "./audio/sample.wav",
    "lrc": "./lyrics/sample.lrc",
    "cover": "./covers/sample.svg",
    "duration": 180,
    "lyricLeadSeconds": 0.5,
    "interludes": []
  }]
}
```

`videoId`는 저장과 순서 유지에 사용하는 고유 ID입니다. 원곡 링크를 사용할 때는 YouTube 영상 ID를 사용합니다. `duration`은 초 단위입니다. `playlistOrder`를 지정하면 모든 곡 ID를 중복 없이 포함해야 합니다.

`playlistOrder`를 변경해 재배포하면 기존 방문자도 새 기본 순서로 시작합니다. 그 뒤 브라우저에서 바꾼 순서는 같은 기본 순서가 유지되는 동안 기억합니다. 이 변경에는 행사 `revision`을 바꿀 필요가 없으며, 저장된 가사 싱크·리드·테마 등 다른 설정은 유지됩니다.

`interludes`에는 `{after: 10, before: 20, start: 15, text: "앞 가사", next: "뒤 가사"}`처럼 두 LRC 행의 시간·문자열과 실제 간주 시작 시간을 넣습니다. 가사를 수정하면 일치하지 않는 표시가 자동 무효화됩니다. LRC 생성기가 기록하는 간주 태그도 사용할 수 있습니다.

선택적인 `review`는 공개 가능한 검토 건수 JSON 경로입니다. `editableResult`는 로컬 편집용 원본 JSON 경로이며 Pages에 배포하지 않습니다. 표지가 참조하는 추가 이미지가 있다면 최상위 `extraAssets` 배열에 경로를 적습니다.

Pages 배포 검증은 `checksums.json`의 URL별 SHA-256을 확인합니다. 자료를 수정·검토한 뒤 다음 명령으로 체크섬을 갱신하고 행사 자료 저장소에 커밋합니다.

```powershell
node scripts/hash-event.mjs C:\events\my-event
node scripts/verify-event.mjs C:\events\my-event
```

코드 저장소의 `EVENT_ASSETS_REF`를 검증한 행사 자료 커밋 SHA로 바꾸고 **Run workflow**를 실행합니다. 현장에서는 재배포할 필요 없이 미리 배포한 링크를 열어 재생합니다. 행사 자료의 `revision`을 변경하면 해당 행사에서 저장했던 브라우저 설정을 새 기본값으로 시작합니다.
