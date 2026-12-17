# Geode iOS 120Hz Installer (LiveContainer + iOS 27 Beta 2 + iPhone 13 Pro Max)

Готовый проект для автоматической сборки пропатченного `.ipa`-установщика **Geode** на последнюю версию **Geometry Dash из App Store** (2.209x / Geode v6.1.0+) через **GitHub Actions** с исправлением всех багов **120 Гц (ProMotion)** и совместимости с **LiveContainer** на **iOS 27 Beta 2**.

---

## Что исправлено по сравнению со стандартным Geode iOS Launcher

Официальная `nightly`-сборка `geode-sdk/ios-launcher` уже содержит фиксы для iOS 27, но в ней сломан 120 Гц в LiveContainer и JIT-less (Issue #234):

1. **Потеря фреймворков ANGLE (`ANGLEGLKit`, `libEGL`, `libGLESv2`)**: в оригинальном `.ipa` они лежат в `GDFrameworks/`, а лаунчер пытается копировать их из `Frameworks/`. Патчер автоматически дублирует их в `Frameworks/` внутри `.ipa`, а `Geode120HzFix.dylib` страхует копирование в контейнер Geometry Dash.
2. **Сброс 120 Гц в JIT-less / LiveContainer**: при перепатче модов `Patcher` пересобирает бинарник из `GeometryOriginal` с `withEntitlements:NO` и теряет `ANGLEGLKit`. `Geode120HzFix.dylib` перехватывает `+[Patcher patchGDBinary:...]` и повторно применяет патч `OpenGLES -> ANGLEGLKit` перед подписью `ZSign`, а также обновляет `PATCH_CHECKSUM`.
3. **Скрытый переключатель 120 Гц**: автоматически включает `FORCE_ANGLE` при первом запуске, чтобы пункт **«Enable 120hz (Experimental)»** сразу был виден в настройках Geode.
4. **Улучшенный `CAHighFPS.dylib` для iPhone 13 Pro Max + iOS 27 Beta 2**:
   - Форсирует `CAFrameRateRange(120, 120, 120)` и `preferredFramesPerSecond = 120` в `CADisplayLink` и `CADynamicFrameRateSource` (с безопасной проверкой классов в рантайме под iOS 27).
   - Включает **Triple Buffering** (`CAMetalLayer.maximumDrawableCount = 3`) для Metal-бэкенда ANGLE, чтобы убрать микрофризы и резкие падения с 120 до 60 FPS по VSync.
   - Корректно ставит рендер на паузу при сворачивании приложения в фон (меньше нагрева и без крашей в iOS 27 Beta 2).
5. **Ключи `Info.plist`**: прописывает `CADisableMinimumFrameDurationOnPhone`, `CADisableMinimumFrameDuration` и `GCSupportsGameMode = true` (автоматический Игровой режим iOS).

---

## Шаг 1. Сборка `.ipa` через GitHub

1. Создай новый репозиторий на GitHub (можно приватный или публичный) и загрузи туда все файлы из этой папки.
2. Перейди на вкладку **Actions** в репозитории (при пуше в ветку `main` сборка запустится автоматически, либо нажми **Build Geode 120Hz IPA** → **Run workflow**).
   - Канал по умолчанию: `nightly` (рекомендуется для **iOS 27 Beta 2** и последней версии GD из App Store).
   - `triple_buffering`: `true` (для стабильных 120 Гц).
3. Дождись окончания сборки (~2–3 минуты).
4. Скачай готовые файлы из раздела **Releases** (`latest-120hz`) или из **Artifacts** внутри завершённого workflow:
   - `Geode-120Hz-iOS27-LiveContainer.ipa`
   - `TuliphookJIT.js` (нужен только если будешь запускать с JIT через StikDebug)

> **Примечание:** Вторая workflow (**Build Geode 120Hz From Source**) собирает лаунчер напрямую из исходников `geode-sdk/ios-launcher`. Используй её, только если хочешь указать свой URL к расшифрованному `.ipa` Geometry Dash через Secret `GD_IPA_URL`. Для **Geometry Dash из App Store** используй основной workflow **Build Geode 120Hz IPA** — в нём сохраняется официальная проверка покупки и автоматическая загрузка ресурсов Geode.

---

## Шаг 2. Установка в LiveContainer на iOS 27 Beta 2

### Важно для iOS 27 Beta 2
- Используй **LiveContainer + SideStore (Nightly)** (устанавливается через [iLoader](https://github.com/nab138/iloader/releases) + **LocalDevVPN** из App Store). Обычный Stable на iOS 26.4+ / iOS 27 не работает.
- **Обязательно отключи `Spoof SDK Version`** в настройках приложения Geode внутри LiveContainer — на iOS 27 эта функция вызывает мгновенный вылет при запуске!
- Если после обновления iOS или настроек приложение крашится на старте: в **LiveContainer → Settings** нажми **5 раз на номер версии** внизу и выбери **Reset Symbol Offsets**.

### Импорт и базовая настройка Geode в LiveContainer
1. Убедись, что на iPhone установлена **последняя версия Geometry Dash из App Store**.
2. В **LiveContainer** перейди в **Apps** → `+` и импортируй `Geode-120Hz-iOS27-LiveContainer.ipa`.
3. **Не делай Geode Shared App** (если он стал Shared, переведи обратно в **Private App**, иначе Geode не увидит сертификат).
4. Зажми иконку **Geode** в LiveContainer → **Settings** и настрой переключатели:

#### Вариант A: JIT-Less (проще всего, работает везде без ПК и VPN при каждом запуске)
- **Spoof SDK Version**: **ВЫКЛ** (обязательно на iOS 27!)
- **Fix File Picker**: **ВКЛ**
- **Fix Local Notification**: **ВКЛ**
- **Use LiveContainer's Bundle ID**: **ВКЛ**
- **Don't Inject TweakLoader**: **ВКЛ**
- **Don't Load TweakLoader**: **ВКЛ**

Затем в **LiveContainer → Settings**:
1. Нажми **Import Certificate from SideStore**.
2. Прокрути вниз до номера версии LiveContainer и **нажми на текст версии 5 раз**.
3. Нажми **Export Cert**.

#### Вариант B: С JIT через StikDebug (поддержка 100% модов, без ПК на iOS 27)
На iOS 27 **StikDebug v3.2.0+** умеет делать pairing прямо на iPhone без компьютера:
1. Установи **StikDebug** через SideStore (не внутри LiveContainer).
2. В StikDebug перейди в `Settings → Pair a Device → Pair iPhone/iPad` (должен быть включён Developer Mode и доступ к локальной сети).
3. В настройках **StikDebug**:
   - Включи **Silent Audio** и **Background Location**.
   - **iPhone 13 Pro Max (чип A15) — это Non-TXM устройство**, поэтому обязательно включи **Always Run Scripts**.
4. Зажми **Geode** в LiveContainer → **Settings**:
   - **Spoof SDK Version**: **ВЫКЛ**
   - **Launch with JIT**: **ВКЛ**
   - **Use LiveContainer's Bundle ID**: **ВКЛ**
   - **Don't Inject TweakLoader**: **ВКЛ**
   - **Don't Load TweakLoader**: **ВКЛ**
   - **JIT Launch Script**: выбери скачанный файл `TuliphookJIT.js`.
5. В **LiveContainer → Settings** выбери JIT Enabler: **StikDebug** (и также сделай Import Certificate / Export Cert по шагам из варианта A).

---

## Шаг 3. Первая настройка Geometry Dash (App Store) и 120 Гц

1. Открой **Geode** через LiveContainer.
2. Нажми **Verify Geometry Dash** — откроется твоя копия из App Store для подтверждения, после чего вернись в Geode.
3. Нажми **Download** и дождись скачивания ресурсов Geometry Dash + Geode.
4. *(Только для Варианта A — JIT-Less)*: открой **Settings** внутри лаунчера Geode → убедись, что **Enable JIT-Less** включён → нажми **Test JIT-Less Mode**.
5. В настройках лаунчера Geode перейди в раздел графики/экспериментальных опций и включи **Enable 120hz (Experimental)** (он уже будет виден без ручного включения `Force ANGLEGLKit`).
6. Нажми **Launch**!

---

## Чек-лист стабильных 120 Гц на iPhone 13 Pro Max

Чтобы ProMotion на iPhone 13 Pro Max держал ровные **120 Гц** без сброса на 60/80 Гц:
- **Настройки iOS → Универсальный доступ → Движение → Ограничение частоты кадров**: должно быть **ВЫКЛ**.
- **Режим энергосбережения**: должен быть **ВЫКЛ** (в нём iOS жёстко режет экран до 60 Гц).
- **Игровой режим iOS (Game Mode)**: должен включаться автоматически при запуске (в `Info.plist` добавлен `GCSupportsGameMode = true`), чтобы iOS отдавала приоритет GPU/CPU и снижала фоновую активность.
- **Внутри Geometry Dash / Geode**:
  - В меню модов (например, Eclipse / Prism Menu) выставь **FPS Bypass / Target FPS = 120** (или VSync / 120 FPS) и включи счётчик FPS для проверки.
  - Если включён Smooth Fix, при просадках на тяжёлых уровнях попробуй переключить Smooth Fix / Force Smooth Fix и проверь, что в `Geode` включён `Enable 120hz (Experimental)`.
- **Нагрев (iPhone 13 Pro Max + iOS 27 Beta 2)**: бета-версии iOS склонны к более раннему троттлингу. Не играй на быстрой зарядке с толстым чехлом — при сильном нагреве iOS сама сбрасывает ProMotion с 120 Гц до 60–80 Гц.
