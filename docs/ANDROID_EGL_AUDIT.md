# Аудит Android / OpenGL ES (EGL) — рабочие заметки

Дата первичного осмотра: 2026-12-30  
Репозиторий: `DeadFallen/reflux-player-64`  
Ветка: `main`  
Исходный commit: `b5319f38521912911321873a5f623b2fec322eaaa6639ff7960ad964c575dd61`

> Это журнал подтверждённых по исходникам наблюдений, а не заявление о завершённом аудите. Vulkan здесь рассматривается только как контрольная/побочная конфигурация. Основная цель — стабильная и быстрая Android-сборка на OpenGL ES 3.1 (EGL).

## 1. Область и ограничения

- Цель: Android ARM64, смартфоны; проверять поведение на реальных GLES/EGL-драйверах, включая Mali.
- Приоритет: стабильность, затем измеряемая производительность без ухудшения качества/функций.
- Не менять системный драйвер, ядро или прошивку устройства.
- Не запускать GitHub Actions для каждого изменения. Сначала статический анализ и доступные локальные проверки; объединять сборочные проверки.
- Не включать игровые файлы/пакеты/скриншоты исходной игры в репозиторий или отчёты. Сохранять требование `Tools/check_clean.py`.

## 2. Подтверждённые наблюдения

### E-001. GLES является экспериментальным путём, а не проверенным основным профилем

**Файлы:** `Player/Config/DefaultEngine.ini`, `Player/Tools/package_android.sh`, корневой `README.md`.

- Android target собирает ES 3.1 (`bBuildForES31=True`), но комментарий в конфигурации явно называет OpenGL экспериментальным выбором; Vulkan включён и используется по умолчанию.
- `package_android.sh` проверяет компиляцию материалов и исключает только `M_DG_Dof` для `GLSL_ES3_1_ANDROID`, поскольку этот материал вызывает внутреннюю ошибку компилятора шейдеров при OpenGL.
- README описывает OpenGL как обходной путь для проблемных Vulkan-драйверов и предупреждает, что фоновой DOF blur в этом режиме нет.

**Риск/влияние:** текущий GLES-путь имеет известное функциональное отличие и потенциально неполное покрытие материалов. Нельзя считать, что успешная APK-сборка автоматически подтверждает корректный GLES runtime.

**Следующие проверки:** инвентаризировать все материалы, которые не компилируются/имеют fallback на GLES; отдельно проверить комнату, Femme, UI, постобработку, тени, видео и переходы между сценами на устройстве.

### E-002. Общие настройки теней потенциально тяжёлые для мобильного GLES

**Файл:** `Player/Config/DefaultEngine.ini`, секция `[SystemSettings]`.

Текущие значения включают `r.ShadowQuality=5`, `r.Shadow.MaxResolution=2048`, `r.Shadow.MaxCSMResolution=2048`, `r.Shadow.CSM.MaxCascades=4`, `r.Shadow.TexelsPerPixelSpotlight=3` и `r.Shadow.TexelsPerPixelPointlight=3`.

**Риск/влияние:** высокие разрешения карт теней и четыре каскада могут увеличивать GPU bandwidth, render-target память и стоимость shadow pass на мобильном GLES. Это пока гипотеза по конфигурации, не доказанный bottleneck.

**Следующие проверки:** снять GPU/CPU frame timings и память в фиксированных сценах; сравнить GLES с исходными настройками и отдельными ступенями снижения shadow resolution/cascades. Не менять значения вслепую: сначала определить визуально приемлемую и стабильную конфигурацию.

### E-003. Кэш изображений удерживает ресурсы, а low-memory режим ограничен порогом примерно 4 GB

**Файл:** `Player/Source/DrunkenGoddess/DGAssets.cpp`; описание интерфейса — `DGAssets.h`.

- Изображения учитываются в `Pics()`; обычный режим удерживает загруженные картинки, low-memory режим освобождает наименее недавно использованные до лимита `LowKeep = 96 MiB`.
- Автоматический low-memory режим включается на Android при физической памяти менее примерно 4700 MiB; есть ручной переключатель.
- BulkData разрешено освобождать после загрузки на GPU, чтобы не хранить вторую копию пикселей в системной памяти.

**Риск/влияние:** на смартфонах с 6–8 GB автоматический low-memory режим не включится, хотя доступная приложению память может быть существенно меньше физической из-за Android и других процессов. Для GLES важны также размер/формат текстур и фактическая GPU memory pressure. При этом принудительное включение LRU-режима может привести к повторным загрузкам и скачкам времени кадра.

**Следующие проверки:** измерить peak RSS/PSS, количество и размер активных текстур, время загрузки/повторной загрузки и поведение после смены сцен. Рассмотреть адаптивный бюджет по доступной памяти/давлению, но не менять текущую политику до измерений.

### E-004. Для видео используется отдельный Android MediaCodec путь; GPU output path ограничен Adreno

**Файлы:** `Player/Source/DrunkenGoddess/DGFemme.cpp`, `Player/Config/DefaultDeviceProfiles.ini`.

- Femme использует два `UMediaPlayer` и две `UMediaTexture`, меняя front/back только после появления кадра; в коде есть таймауты ожидания и диагностика отсутствующего кадра.
- `Electra.AndroidUseGpuOutputPath=1` включён только в профилях Adreno. Комментарий конфигурации объясняет, что экспериментальный GPU output path приводил к отсутствию видео и сбоям на Mali/PowerVR.
- На Android в C native importer есть отдельная реализация упаковки/уменьшения видео через NDK MediaCodec (`native/reflux_video.c`).

**Риск/влияние:** не переносить Adreno GPU output path на Mali без проверки конкретного движкового пути и драйвера. GLES-воспроизведение должно тестироваться с текущим безопасным output path, отдельно от importer encode/decode.

**Следующие проверки:** длительное воспроизведение и смена роликов, конец ролика/loop, первый кадр, пауза/возобновление, разные разрешения и кодеки; проверить рост памяти и задержки декодирования на GLES.

### E-005. Android сборочная цепочка в репозитории рассчитана на macOS-хост и не имеет истории CI запусков

**Файлы:** `tools/build_android.sh`, `native/build.sh`, `Player/Tools/package_android.sh`, `.github/workflows/native-libs.yml`.

- Android importer/native libraries build script выбирает NDK toolchain `darwin-x86_64` и ожидает SDK/NDK в macOS-пути.
- Полная Unreal Android APK packaging script ожидает Unreal Engine 5.8, Java 21, Android SDK и NDK 27.2 в конкретных каталогах macOS.
- Единственный workflow в `.github/workflows` — `native-libs.yml`, который собирает Windows ASTC encoder; Android APK workflow в проверенной структуре не обнаружен.
- На момент аудита GitHub API вернул `total_count: 0` для Actions runs.

**Риск/влияние:** нельзя рассчитывать на воспроизводимую Android-сборку из GitHub Actions без отдельной инфраструктуры Unreal/SDK/NDK и лицензированного движка. Сборку APK следует выполнять на подготовленном macOS-хосте; Actions не запускать без реальной необходимости.

**Следующие проверки:** описать точные версии toolchain и входные артефакты; проверить, что native libraries и APK собраны для arm64 и 16 KB page-size совместимости; добавить дешёвые статические проверки отдельно от тяжёлой сборки.

## 3. Приоритеты дальнейшего аудита

| ID | Направление | Приоритет | Что требуется доказать |
|---|---|---:|---|
| A-01 | GLES shader/material compatibility | Критический | Полный список shader compile failures и runtime material fallbacks |
| A-02 | GLES frame-time profiling | Критический | Game/Render/RHI thread и GPU timings в фиксированных сценах |
| A-03 | Texture cache / memory budget | Высокий | Peak RSS/PSS, GPU texture footprint, повторные загрузки |
| A-04 | Shadows/post-process cost | Высокий | Вклад shadow passes, DOF/blur и других post-process эффектов |
| A-05 | MediaTexture/video lifecycle | Высокий | Frame delivery, stalls, decoder memory, repeated open/close |
| A-06 | Android input/display/lifecycle | Средний | Rotation, resume/pause, surface recreation, touch/UI |
| A-07 | Native importer | Средний | Codec bounds/error handling, frame buffer layout, cleanup on failures |
| A-08 | Build reproducibility | Средний | Повторяемость arm64 APK и native libraries на зафиксированном toolchain |

## 4. Правила принятия оптимизаций

1. Для каждого изменения записывать исходное поведение, гипотезу, затронутые файлы и ожидаемый эффект.
2. Не менять несколько подсистем одновременно, если это мешает установить причину результата.
3. Сравнивать GLES build на одной сцене, разрешении, качестве и последовательности действий.
4. Измерять минимум: средний/95-й percentile frame time, длительность shader warm-up, RSS/PSS, время загрузки сцены/ролика, число пропусков/зависаний.
5. Считать оптимизацию принятой только если нет регрессий в стабильности и визуально значимых материалах.
6. После каждого завершённого этапа обновлять этот документ и краткий changelog.

## 5. Что пока НЕ менялось

На этапе первичного осмотра исходники не изменялись, настройки рендеринга не менялись, сборки и GitHub Actions не запускались. Все пункты выше — подтверждённые конфигурацией факты либо явно помеченные гипотезы; runtime-производительность ещё требует измерений.


## 6. Уточнение приоритета: производительность GLES — основная задача

**Дата:** 2026-12-30  
**Статус:** investigating; runtime bottleneck ещё не измерен.

Пользователь подтвердил, что приложение запускается и работает; основная жалоба — низкий FPS. Поэтому совместимость и исправление отсутствующих объектов не являются текущей главной задачей, если они не влияют на производительность или не вызывают регрессии. Приоритет смещён на профилирование и оптимизацию работающего GLES/EGL пути.

### E-006. Android имеет отдельные overrides рендеринга

**Файл:** `Player/Config/Android/AndroidEngine.ini`.

Подтверждены Android-specific значения:
- `r.ScreenPercentage=75`;
- `r.ShadowQuality=3`;
- `r.Shadow.MaxResolution=1024`;
- `r.Shadow.MaxCSMResolution=1024`;
- `r.Shadow.TexelsPerPixelSpotlight=1.5`;
- `r.Shadow.TexelsPerPixelPointlight=1.5`;
- `r.Mobile.ShadingPath=1` (deferred);
- `r.MobileHDR=True`;
- `r.Mobile.AntiAliasing=1`;
- `r.GPUScene.UploadEveryFrame=1`.

Комментарий рядом с `r.ScreenPercentage=75` указывает, что сцена рисуется в трёх четвертях разрешения, UI и текст остаются чёткими; исходная причина — около 9 FPS на телефоне. Это историческое пояснение в исходнике, а не актуальный benchmark текущей сборки.

**Важное исправление интерпретации E-002:** высокие shadow values из `DefaultEngine.ini` не следует считать фактическими Android runtime значениями без проверки порядка загрузки конфигураций. AndroidEngine.ini содержит более низкие platform-specific overrides. Текущий bottleneck нельзя приписать теням только по общему ini.

**Кандидат на измерение:** `r.GPUScene.UploadEveryFrame=1` был включён для исправления визуальной ошибки на Adreno 619; комментарий сообщает, что на том тесте скорость осталась 18.2 FPS. Не удалять и не менять без проверки корректности сцены на разных драйверах. Проверить CPU/Render/RHI стоимость повторной загрузки GPU Scene, если доступен профайлер.

### E-007. Видеовывод имеет известную цену на Render Thread и vendor-specific ускорение

**Файл:** `Player/Config/DefaultDeviceProfiles.ini`.

Комментарий фиксирует исторический тест на Redmi с Adreno 619: CPU copy path занимал около 45 ms на кадр на Render Thread (примерно 20 FPS), экспериментальный GPU output path — около 12 ms (примерно 30 FPS). Путь включён только для Adreno профилей; исходник предупреждает о проблемах на Mali/PowerVR. Это не универсальная настройка и не доказательство, что текущий низкий FPS вызван видео.

**Следующая проверка:** определить, низкий FPS наблюдается постоянно или только при воспроизведении Femme/video. Сравнить сцены без видео и с видео, если есть доступ к устройству и одинаковому сценарию. Не включать Adreno-only путь на других GPU.

### E-008. Нет измеренного текущего runtime bottleneck

Пока не получены актуальные GPU/CPU frame timings, FPS/frame-time по фиксированной сцене и фактический runtime список CVars, нельзя достоверно решить, что ограничивает FPS: GPU shading/bandwidth, shadow pass, CPU/Game Thread, Render Thread, RHI synchronization, MediaTexture или загрузка ресурсов.

**Следующий технический шаг:** сделать минимальный, дешёвый диагностический проход по исходникам: найти доступные Unreal stats/profiling hooks, существующие логгеры/команды и места, где можно включить диагностические показатели без постоянных затрат в release. Затем зафиксировать способ получить один сопоставимый runtime capture. Не добавлять постоянные per-frame логи и не запускать Actions ради этого.

### Реестр производительности

| ID | Наблюдение | Доказанность | Действие |
|---|---|---|---|
| PERF-01 | Android internal resolution = 75% | Подтверждено конфигом | Проверить фактическое значение и качество |
| PERF-02 | Android shadow overrides ниже общих | Подтверждено конфигом | Не снижать тени повторно без профиля |
| PERF-03 | GPUScene upload every frame | Подтверждено конфигом и комментарием об исправлении | Проверить стоимость только при наличии профиля |
| PERF-04 | Video CPU copy может занимать большую часть frame budget | Исторический замер, Adreno 619 | Сравнить видео/не-видео сценарии |
| PERF-05 | Основной текущий bottleneck | Не установлен | Снять CPU/GPU timings |


## 7. Целевой GPU уточнён: ARM Mali-G52 MC2

**Дата:** 2026-12-30  
**Статус:** target confirmed by user; runtime measurements pending.

Пользователь уточнил, что целевой графический процессор — **ARM Mali-G52 MC2**. Оптимизации должны быть ориентированы на Mali GLES/EGL, а не на Adreno. При этом не следует считать все устройства с Mali-G52 одинаковыми: важны SoC, частоты/thermal state, Android vendor driver, GLES version/extensions, разрешение дисплея и конкретная версия прошивки.

### Mali-specific guardrails

- Не включать `Electra.AndroidUseGpuOutputPath=1`: в `DefaultDeviceProfiles.ini` этот экспериментальный путь ограничен Adreno, а комментарии в исходнике отмечают проблемы на Mali/PowerVR.
- Не переносить Qualcomm/Adreno-специфичные настройки, workarounds или выводы benchmark на Mali.
- Не предполагать, что deferred shading, framebuffer fetch, texture formats или конкретные GLES extensions одинаково реализованы на разных Mali драйверах.
- Не отключать `r.GPUScene.UploadEveryFrame=1` до проверки визуального дефекта, который он исправляет, и измерения стоимости на Mali.
- Не снижать ScreenPercentage/тени ещё сильнее до получения baseline. В AndroidEngine.ini уже установлены 75% и shadow quality 3 / 1024 px.

### План измерений для Mali

1. Записать точные renderer/vendor/version strings из GLES, EGL version, extensions и Android build/driver identifiers.
2. Зафиксировать native display resolution, фактический render resolution и текущие runtime CVars.
3. Снять одинаковые captures в трёх режимах: статичная игровая сцена, активная сцена с персонажами/освещением, Femme/video. По возможности повторить после прогрева и при контролируемой температуре.
4. Разделить CPU frame time (Game/Render/RHI) и GPU frame time; если GPU timestamp queries недоступны/ненадёжны, использовать Android GPU Inspector/Perfetto или vendor-supported profiling, не подменяя GPU time общим frame time.
5. Проверить bandwidth/overdraw и стоимость render targets, теней, deferred lighting, post-process и MediaTexture.
6. Менять только один параметр за раз; записывать FPS и frame-time p50/p95/p99, память, температуру/thermal throttling и визуальные регрессии.

**Неизвестно на текущем этапе:** фактическая версия Mali driver на тестовом устройстве, наличие и корректность GPU timestamp support, а также какой из проходов ограничивает FPS. Поэтому никаких Mali-specific runtime оптимизаций пока не объявляется проверенными.

## 8. Исходниковый аудит performance hooks и per-frame работы

**Дата:** 2026-12-31  
**Статус:** source-level findings; runtime profiling ещё не выполнен.

### E-009. Адаптивное разрешение реализовано, но активация не подтверждена

**Файлы:** `Player/Source/DrunkenGoddess/DGScript.cpp`, `Player/Source/DrunkenGoddess/DGDirector.h`.

- `UDGDirector::Tick()` вызывает `PhoneResTick(Dt)` каждый активный кадр.
- `PhoneRes(Pct, Fps)` устанавливает `GResMax`, `GResNow`, frame budget и применяет `r.ScreenPercentage`.
- `PhoneResTick()` сразу выходит, если `GResMax <= 0`; начальное значение `GResMax=-1`.
- Внутри `DGScript.cpp` найдено определение `PhoneRes`, но не найдено ни одного вызова этой функции.

**Вывод:** адаптивное разрешение может оставаться выключенным, несмотря на постоянный вызов тикера. Перед любыми изменениями ScreenPercentage необходимо завершить проверку call sites по всему C++ модулю и выяснить, не вызывается ли функция из внешнего/генерируемого кода. Не включать её автоматически без проверки выбранного quality cap, GPU timing и поведения на Mali.

**Особенность измерителя:** `PhoneResTick` использует `RHIGetGPUFrameCycles(0)`, если значение больше 1 ms, иначе подставляет `Dt * 1000`. Второй вариант является длительностью игрового кадра, а не чистым GPU time. В диагностике эти два источника нельзя смешивать или подписывать одинаково. Нужна явная маркировка GPU timing available/fallback.

### E-010. Уже существуют мобильные механизмы управления тенями

**Файл:** `Player/Source/DrunkenGoddess/DGScript.cpp`.

- `PhoneShadows(World, Quality)` на Android/iOS ограничивает число видимых spotlight shadows по качеству.
- При низком качестве отключает тени у статических mesh actors уровня, сохраняя тени у персонажей/прочих компонентов.
- Комментарий в исходнике содержит исторический Mali-G57 замер: переход с 13 до 19 FPS после отключения теней примерно у 260 объектов; уменьшение shadow maps само по себе заметного эффекта не дало.
- В найденном исходниковом call site `PhoneShadows` вызывается из обработчика переключения actor tags/состояния освещения. Не доказано, что он применяется при начальной загрузке сцены.

**Вывод:** это сильное направление для дальнейшей проверки, но старый Mali-G57 замер нельзя считать результатом для Mali-G52 MC2. Сначала подтвердить фактическое качество и момент вызова на Android; затем измерить отдельный shadow-on/off capture на одном и том же уровне. Не менять глобальные ini shadow values вслепую.

### E-011. Кандидаты на CPU/per-frame стоимость в игровом коде

**Файлы:** `DGFirefly.cpp`, `DGStage.cpp`, `DGScreen.cpp`, `DGScript.cpp`.

- `ADGFirefly::Tick` симулирует частицы и trail на CPU, пересобирает transform array, обновляет custom instance data и вызывает `BatchUpdateInstancesTransforms` каждый кадр. По комментарию класса эффект относится к появлению светлячков вокруг Femme при исчезновении; это не доказанный постоянный bottleneck обычной игровой сцены.
- `ADGSprite::Tick` обновляет движение/масштаб/opacity и animated texture frames. Стоимость зависит от числа активных sprite actors.
- `UDGScreen::NativeTick` проходит активные widget animations, font fitting и movie playback state. Стоимость зависит от количества активных экранов/анимаций/роликов.
- `UDGDirector::Tick` выполняет несколько обновлений состояния и camera, включая `WallGlow`; это следует профилировать по CPU thread, а не считать автоматически дорогим.
- `PhoneShadows` использует итераторы компонентов и сортировку spotlight lights, но вызывается при изменении соответствующего состояния, а не как постоянная per-frame операция.

**Вывод:** это список точек для профилирования CPU/Game/Render thread. Никакой из этих участков пока не изменён: без runtime capture оптимизация может просто переместить нагрузку или повредить анимации/эффекты.

### Следующий минимальный диагностический проход

1. Завершить поиск всех вызовов `PhoneRes` и `PhoneShadows` в модуле и внешних точках интеграции.
2. Определить способ включить UE `stat unit`, `stat gpu`, CSV Profiler или эквивалентный capture в development build без постоянного release overhead.
3. Зафиксировать отдельные captures: обычная сцена без видео, активная сцена с анимациями, Femme/video.
4. Разделить GPU timing от fallback frame duration и CPU Game/Render/RHI.
5. Не вносить runtime optimization до первого воспроизводимого capture на Mali-G52 MC2.

## 9. Уточнение E-009: фактическая активация PhoneRes найдена

**Дата:** 2026-12-31  
**Файл:** `Player/Source/DrunkenGoddess/DGUI.cpp`.

Предыдущая формулировка E-009 о том, что вызов `PhoneRes` не найден, была неполной. Проверка полного `DGUI.cpp` обнаружила вызов в `UDGUI::ApplySettings()`:

- `UDGDirector::PhoneRes(Pct, Get(EDGSet::FrameRate) == 0 ? 30 : 60)`;
- перед этим задаётся масштаб разрешения через `UGameUserSettings::SetResolutionScaleValueEx(Pct)`;
- `PhoneShadows(GetWorld(), Get(EDGSet::Quality))` вызывается там же;
- `UDGDirector::Tick()` вызывает `PhoneResTick(Dt)`.

### E-012. First-run PhoneRes activation зависит от viewport lifecycle

В `UDGUI::Initialize()` прямой вызов `ApplySettings` пропускается для новой установки:

```cpp
if (!bNew && !GIsEditor) ApplySettings(Settings->V, Settings->Language);
```

Однако до этого условия регистрируется Android `FViewport::ViewportResizedEvent` callback. Он откладывает вызов `ApplySettings` на 0,1 с, если высота экрана валидна и отличается от `SizedFor`. В `DGUI.h` поле `SizedFor` инициализируется нулём. Поэтому первое событие resize с валидной высотой может активировать PhoneRes даже на новой установке.

**Подтверждённый вывод:** прямой вызов `ApplySettings` в Initialize пропускается, но это не доказывает, что PhoneRes остаётся неактивным до ручного изменения настроек. Наличие и порядок первого viewport resize event нужно проверить на устройстве. Не вызывать весь ApplySettings дополнительно, пока runtime capture не подтвердит проблему: этот метод также меняет scalability, shadows, frame cap и window/resolution setup.

### E-013. Frame-rate budget и качество измерения

- При `EDGSet::FrameRate == 0` в PhoneRes передаётся 30 FPS; для остальных вариантов передаётся 60 FPS. Значение 2 (unlimited/VSync) также получает бюджет 60 FPS, что может не соответствовать реальному режиму.
- `PhoneResTick` использует `RHIGetGPUFrameCycles(0)`, если результат больше 1 ms; иначе подставляет `Dt * 1000`. Последнее — длительность игрового кадра, не GPU-only time.
- При активном адаптивном разрешении `r.ScreenPercentage` меняется через CVar. `SetResolutionScaleValueEx(Pct)` задаёт начальное значение из настроек; при следующем ApplySettings исходный процент будет рассчитан заново.

**Рекомендация для следующего изменения:** отдельно проверить режимы 30/60/unlimited и наличие GPU timing на Android GLES/Mali. Не менять frame-budget mapping до измерения и воспроизведения проблемы.

### Runtime profiling checklist

Для Development/Test build, если команды доступны в конкретной сборке UE:
- `stat unit` — Game/Draw/RHI frame timing;
- `stat gpu` — GPU pass timings, если поддерживаются RHI/драйвером;
- `stat scenerendering` и `stat slate` — renderer/UI overhead;
- `stat rhi` — RHI counters;
- `csvprofile start` / `csvprofile stop` — CSV capture, если включён CSV profiler.

На Android production/Shipping build консольные команды могут быть недоступны. В этом случае использовать отдельный диагностический Development build или Android GPU Inspector/Perfetto. Не включать постоянный verbose profiling в release. Собирать одинаковые captures для GLES: стартовая сцена, активная сцена, Femme/video; повторить после прогрева и с контролем температуры. Для каждого capture отдельно записывать режим frame cap и фактический ScreenPercentage.

## 9. Проверка реальных call sites PhoneRes и PhoneShadows

**Дата:** 2026-12-31  
**Статус:** исходниковая проверка завершена; runtime activation ещё не измерена.

- UDGDirector::PhoneRes вызывается из UDGUI::ApplySettings() в DGUI.cpp. Вызов передаёт Pct и budget 30 FPS только для FrameRate == 0, во всех остальных режимах передаёт 60 FPS.
- UDGDirector::PhoneResTick вызывается в начале UDGDirector::Tick() в DGScript.cpp. Сам UDGDirector имеет IsTickable() { return !IsTemplate() && bRunning; }, поэтому адаптация не обновляется, когда director не выполняет игровой сценарий. Сравнение FPS в меню и сцене должно учитывать это различие.
- UDGUI::Initialize() пропускает прямой вызов ApplySettings() для новой установки (bNew == true). Однако Android viewport resize callback зарегистрирован до этого условия. Он вызывает ApplySettings() через 0,1 с, если Screen().PrimaryDisplayHeight > 0 и высота отличается от SizedFor. SizedFor инициализируется нулём. Поэтому на первом запуске PhoneRes может активироваться после resize event; гарантировать отсутствие активации без runtime capture нельзя.
- PhoneShadows вызывается как из ApplySettings(), так и из UDGDirector::Layer() при переключении actor tags/освещения. Это подтверждает повторное применение политики теней, но не доказывает её стоимость в кадре: вызов не является per-frame hook.
- PhoneResTick() использует RHIGetGPUFrameCycles(0), если результат больше 1 ms; иначе использует Dt * 1000. Fallback — длительность кадра, а не GPU-only timing. В логах и профилях эти источники нельзя объединять под названием GPU time.

### E-014. First-run PhoneRes activation зависит от viewport resize event

**Файлы:** DGUI.cpp, DGUI.h.

Новая установка не вызывает ApplySettings() непосредственно из Initialize(), но регистрирует Android ViewportResizedEvent callback. Поле SizedFor начинается с нуля, поэтому первое событие с валидной высотой экрана должно пройти условие H != SizedFor и отложенно вызвать ApplySettings(). Реальный порядок и наличие события на Android ещё не подтверждены на устройстве.

**Решение:** не менять стартовый lifecycle и не вызывать весь ApplySettings() без runtime доказательства. Сначала снять холодный старт на чистой установке, записать r.ScreenPercentage, GResMax (если доступен через диагностику) и логи settings:.

### E-015. Adaptive resolution tick привязан к активному UDGDirector

**Файлы:** DGDirector.h, DGScript.cpp.

UDGDirector::IsTickable() возвращает bRunning; PhoneResTick() находится внутри UDGDirector::Tick(). Следовательно, динамическое разрешение получает новые samples только в активном gameplay/script lifecycle. Меню, загрузочные промежутки и состояния после Stop() не дают samples через этот механизм. Это не обязательно ошибка, но baseline должен явно разделять меню и игровые сцены.

### E-016. Unlimited/VSync budget остаётся фиксированным на 60 FPS

ApplySettings() включает VSync при FrameRate == 2 и снимает frame-rate limit (0), однако PhoneRes() получает 60 FPS budget для любого значения FrameRate, кроме 0. На дисплеях с частотой выше 60 Hz adaptive resolution может оценивать нагрузку по более мягкому бюджету, чем фактическая частота обновления. На 60 Hz это соответствует текущему поведению. Не менять mapping до проверки реального display refresh rate, VSync и frame pacing на целевом устройстве.

## 10. Диагностический план следующего прохода

1. Сравнить чистую установку и сохранённые настройки: холодный запуск, первый viewport resize, вход в первую сцену, открытие/закрытие меню.
2. Записать фактические r.ScreenPercentage, r.MobileContentScaleFactor, display refresh rate, frame cap/VSync и renderer string.
3. В одинаковой сцене получить stat unit, stat gpu, stat scenerendering, stat slate, stat rhi и CSV capture, если эти команды доступны в используемой Development-сборке.
4. Отдельно помечать GPU frame cycles и fallback Dt * 1000; если GPU timing не поддерживается/возвращает недостоверные значения, использовать Perfetto/Android GPU Inspector как независимый источник.
5. Сравнить активный gameplay tick с меню, где UDGDirector::IsTickable() false. Не трактовать отсутствие dynamic resolution в меню как отсутствие работы механизма в игре.

Runtime APK, device capture и Actions в этом проходе не запускались. Изменения исходников не вносились.

### E-017. Diagnostic Android package configuration already exists, but no project-specific stat capture path is wired

**Files:** Player/Tools/package_android.sh, Player/Source/RefluxPlayer.Target.cs, Player/Source/DrunkenGoddess/DGMod.cpp.

- The Android packaging script accepts Shipping or Development and passes the selected value as BuildCookRun client config. Therefore a Development APK can be packaged without creating a second build script.
- Android also has the in-game test menu (DGMod; touch T button), and the code has selected command-line diagnostics such as DGTrace. The inspected module does not expose a dedicated in-game profiling panel or a project-owned CSV capture workflow.
- The packaging script always passes -nodebuginfo to BuildCookRun but separately extracts libUnreal.so symbols from the existing Binaries/Android tree. The actual usefulness of those symbols for a Development package depends on the matching build artifacts; do not assume the script creates a fully instrumented profiler build.

**Next check:** before editing C++, verify on the actual UE 5.8 Development APK whether the built-in stat commands are reachable through the Android input/console path and whether CSV profiling is compiled in. If not, add a narrowly gated diagnostic path only after selecting the lowest-risk way to expose it. No persistent per-frame logging.

### E-018. В проекте уже есть встроенный Android performance sampler и отчёт

**Файлы:** DGCrumb.cpp, DGMod.cpp, DrunkenGoddess_UPL.xml.

- `FCoreDelegates::OnEndFrame` собирает samples на каждом завершённом кадре: `FApp::GetDeltaTime()`, `GGameThreadTime`, `GRenderThreadTime`, `GRHIThreadTime`, `RHIGetGPUFrameCycles(0)`.
- Каждые 10 секунд `Watch()` пишет `speed:` и `memory:` в заметки. `PerfSay()` формирует FPS как N / sum(frame delta), slowest frame, долю кадров медленнее 25 FPS, среднее время Game/Render/RHI/GPU и текущие `r.ScreenPercentage` + viewport dimensions.
- В Android test menu, PageLook → Report → Save a report now, `DGReportNow()` немедленно фиксирует текущий speed/memory sample и создаёт `Downloads/RefluxPlayer-report.txt`. Java report включает app/device/Android info, собственные заметки текущего запуска и Android logcat. Отдельный постоянный лог доступен в `Android/data/com.refluxplayer.app/files/Logs/RefluxPlayer.log` (до 2 x 4 MB, предыдущие пять запусков сохраняются).
- Значит, для первого baseline не нужно сразу добавлять `stat` UI или новый sampler: в проекте уже есть основной набор thread/frame-time counters и механизм экспорта.

### E-019. Ограничения текущего sampler и корректное чтение

- `PerfSay()` отдаёт средние значения, максимальный frame delta и процент кадров медленнее 40 ms; p50/p95/p99 не рассчитываются.
- GPU time суммируется напрямую из `RHIGetGPUFrameCycles(0)`. Ноль может означать недоступный GPU timing, но формат отчёта сейчас печатает `chip 0.0` без отдельного статуса. Нельзя трактовать это как реальное отсутствие GPU-нагрузки.
- `FDGMod::Tick()` отдельно сглаживает `Fps` через `Lerp(..., .05)`. Надпись в test overlay является сглаженной оценкой, не raw FPS и не заменяет `speed:` sample из DGCrumb.
- Samples добавляются в `OnEndFrame` после engine frame. `Game`, `Render`, `RHI` и `GPU` являются накопленными средними по окну, а не p95 и не строго независимыми величинами. Не складывать эти значения между собой.
- `DGReportNow()` вызывает `PerfSay()` и сбрасывает накопитель. Для последовательных A/B captures нажимать Save a report now только в конце каждого отдельного тестового окна; иначе окно измерения будет искусственно укорочено.

**Рекомендуемый baseline без изменений кода:**

1. Запустить игру, дождаться прогрева shaders/сцены и стабилизации температуры; записать используемый renderer (Vulkan или OpenGL) и режим Swappy.
2. В одной и той же сцене и позиции дать игре стабилизироваться не менее 20–30 секунд.
3. В test menu открыть PageLook → Report → Save a report now. Не открывать меню до завершения измеряемого окна, поскольку само меню меняет нагрузку.
4. Повторить три раза для одной сцены с одинаковой последовательностью действий. Отдельно собрать idle/menu и активную сцену, не сравнивать их как один workload.
5. Забрать `Downloads/RefluxPlayer-report.txt`; дополнительно при необходимости взять `Android/data/com.refluxplayer.app/files/Logs/RefluxPlayer.log`. Передавать отчёт целиком, не обрезать строки `speed:`, `memory:`, `engine ready`, `drawing with` и строки Mali/EGL/GLES.
6. Для GLES и Vulkan сделать отдельные captures; не менять ScreenPercentage, shadows, Swappy или другие параметры между baseline captures.

На этом этапе отдельный C++ profiling panel не требуется. Следующее улучшение после получения реальных отчётов — добавить в PerfSay явный статус GPU timing и percentile frame-time только если текущие данные окажутся недостаточными.


### E-020. Первый реальный capture: меню быстрое, игровая сцена резко упирается в RHI/GPU; видеопуть — главный кандидат для изоляции

**Источник:** пользовательский `Downloads/RefluxPlayer-report.txt`, Reflux Player 0.2.8, Xiaomi 2409BRN2CY / MT6768, Mali-G52 MC2, Android 16. Capture от 2026-12-31. Это runtime evidence с одного устройства и одного запуска, не универсальный результат для всех Mali.

**Измерения приложения:**
- В меню с 00:57:43 по 01:01:23 FPS держится примерно 56.4–59.8; Game 3.1–5.6 ms, Render 2.6–4.6 ms, RHI 3.3–4.1 ms, GPU/chip 8.2–11.4 ms, ScreenPercentage 100%.
- Переход в `scene: match, level 1` отмечен в 01:01:31. На 01:01:33 ещё зафиксировано 44.4 FPS, но затем в 01:01:43 скорость падает до 6.1 FPS и остаётся около 6.1–6.9 FPS до конца capture.
- В игровой сцене: Game 13.2–21.2 ms, Render 20.6–24.9 ms, RHI 126.2–154.8 ms, GPU/chip 45.9–50.4 ms. ScreenPercentage уже снижен до 80%, но падение сохраняется.
- Память приложения в сцене около 1.58–1.79 GB; свободная системная память в этих строках около 2.39–2.56 GB. Этот capture не указывает на системное исчерпание RAM как непосредственную причину падения FPS.

**Android logcat в том же capture:**
- После начала провала видны повторные MediaCodec H.264 decoder instances `c2.mtk.avc.decoder` (IDs 132, 133, 134 и последующий 135), форматы видео 1920x1080 и frame-rate около 24 FPS.
- MediaCodec сообщает большие задержки между выводом кадров: отдельные интервалы примерно 110–417 ms; в нескольких окнах BufferQueue показывает большое число pending video frames (например 34 enqueued / 8 acquired / 26 pending; позднее 47 / 13 / 34).
- `ElectraTextureSample` сообщает GLES renderer Mali-G52 MC2 и существующий GL context version 3.2; новые SurfaceTexture/BufferQueue подключения появляются повторно во время низкого FPS.
- Это согласуется с проблемным video-to-texture / MediaCodec / SurfaceTexture путём и может объяснять часть RHI/GPU ожидания. Но logcat начинается уже после начала падения FPS, поэтому он не доказывает, что видео является единственной причиной. Требуется контролируемый A/B capture с отключённым/неактивным видео и отдельный capture той же сцены с видео.

**Вывод и приоритет:**
- Базовый EGL/GLES запуск на Mali-G52 подтверждён: меню стабильно работает около 60 FPS. Это не проблема «OpenGL не работает».
- Первичный bottleneck находится в workload игровой сцены, где резко растут RHI и GPU frame timings. Нельзя списывать всё на CPU: RHI/GPU показатели намного выше menu baseline.
- P0: изолировать MediaTexture/Electra video playback и повторные SurfaceTexture/decoder lifetimes; проверить, не продолжают ли скрытые/неактивные видеосэмплы декодирование и не создаются ли новые decoder/surface экземпляры чаще необходимого.
- P0: сопоставить один и тот же match level с video playback enabled/disabled, сохранив одинаковые камеру, качество, ScreenPercentage, renderer и состояние прогрева. Снимать по 20–30 секунд после перехода и отдельно отмечать, идёт ли cutscene/film.
- P1: после видео A/B отдельно профилировать RHI submission / GPU workload сцены: draw calls, shadow passes, render targets, material passes и sync/wait. Не менять глобально тени, HDR, shading path или ScreenPercentage на основании одного capture.
- Не включать Adreno-only `Electra.AndroidUseGpuOutputPath` на Mali. Никаких изменений системного драйвера.

**Изменения кода по результатам этого capture:** пока не вносились. Это baseline diagnosis, не основание для рискованного глобального renderer tweak.


**Дополнительная проверка исходников после capture:**
- `UDGScreen::Movie()` в `Player/Source/DrunkenGoddess/DGScreen.cpp` создаёт `UMediaPlayer` + `UMediaTexture` для конкретного UImage, привязывает texture к UI material и вызывает `OpenFile()`. При повторном использовании того же Image объект плеера переиспользуется, но файл открывается заново.
- `UDGScreen::StopMovies()` вызывает `Close()` у каждого MediaPlayer и очищает массив. `UDGUI::Close()` вызывает `StopMovies()` перед удалением screen из stack.
- `UDGDirector::FrontFilm()` в `DGMatch.cpp` создаёт skill overlay и открывает фильм через `Skill->Movie(...)`; при завершении overlay снимается через `Drop(Skill)`. Следовательно, штатный путь закрытия movie существует. Наличие нескольких MediaCodec IDs само по себе ещё не доказывает утечку или одновременную работу всех decoder instances.
- При этом logcat показывает повторные SurfaceTexture/BufferQueue и ElectraTextureSample setup в течение одного низко-FPS окна. Следующий source audit должен установить, сколько MediaPlayer/MediaTexture реально активны одновременно, что именно вызывает повторный OpenFile и закрываются ли предыдущие decoder instances до создания следующих.


### E-021. Android render scale pinned to 100% for a valid performance baseline

**Дата:** 2026-12-31. **Цель:** Redmi 14C / Mali-G52 MC2.

Повторная проверка UDGUI::ApplySettings() и UDGDirector::PhoneResTick() показала, что базовое значение r.ScreenPercentage не было фактическим пределом:
- AndroidEngine.ini задавал 75%, но ApplySettings() пересчитывал render scale из пользовательского пункта Resolution и передавал его в SetResolutionScaleValueEx() / PhoneRes().
- PhoneResTick() затем динамически снижал значение вплоть до 80% от выбранного максимума, когда GPU/frame-time превышал бюджет. Поэтому в capture можно было увидеть 100% в меню и 80% после перехода в тяжёлую сцену.
- Для нового baseline это смешивало изменение разрешения с измерением нагрузки сцены и скрывало фактическую стоимость рендера на native scale.

**Изменения:**
- Player/Config/Android/AndroidEngine.ini: r.ScreenPercentage=100.
- Player/Source/DrunkenGoddess/DGUI.cpp: Android ApplySettings() теперь передаёт Pct=100; исходный выбор scale для остальных платформ сохранён.
- Player/Source/DrunkenGoddess/DGScript.cpp: Android PhoneResTick() больше не меняет ScreenPercentage; iOS adaptive controller сохранён без изменения.
- Итого Android render scale фиксирован на 100% и в конфиге, и в runtime settings, и после запуска gameplay tick. Это не отключает VSync/frame cap и не меняет разрешение UI/экрана.

**Ожидаемое следствие:** FPS в тяжёлой сцене может стать ниже, чем при прежнем автоматическом снижении до 80%. Это намеренно для сопоставимого baseline, а не заявление об улучшении FPS. Следующая оптимизация должна уменьшить стоимость видеопути/рендера при сохранении 100%, а не скрывать её снижением разрешения.

**Проверки:** изменения исходников и конфигурации внесены в main; GitHub source-level diff проверяется отдельно. APK, компиляция Unreal и runtime capture на устройстве в этом проходе не запускались. Не считать 100% runtime подтверждённым до следующего отчёта с устройства.


### E-022. Femme movie pipeline uses intentional two-player overlap; decoder IDs need lifetime correlation

**Дата:** 2026-12-31. **Исходники:** DGFemme.cpp / DGFemme.h, DGScript.cpp, DGScreen.cpp, DGMatch.cpp.

Обнаружен отдельный и существенный видеопуть, который не покрывался предыдущим анализом только UDGScreen:
- ADGFemme создаёт в BeginPlay() два UMediaPlayer и две UMediaTexture, связанные с одним plane/material.
- Standby() выбирает один из семи standby movies и запускает его как loop.
- PlayFam() вызывает ADGFemme::Play(), а тот вызывает Open() для следующего ролика.
- Open() закрывает back player, создаёт для него новую MediaTexture, затем открывает новый файл. Текущий front player остаётся активным, пока новый back player не выдаст первые кадры.
- В Tick() новый texture принимается только после Ready >= 2. После swap старый texture отсоединяется от MediaPlayer, а старый player закрывается. Это явная double-buffer схема, чтобы не показывать пустой кадр при смене фильма.
- На Android Ended() откладывает отсоединение финального кадра на 0.25 секунды, потому что decoder может отдать последний кадр после окончания media clock.
- StandbyMovies содержит файлы STANDBY_A_TYPEA_20261014/T_FAM_STANDBY_A_TYPEA_01..07. Поэтому совпадение имён STANDBY в логе указывает на Femme standby movie path, а не на текстуры рта.

**Интерпретация:**
- Одновременно активные два Femme decoder/player во время перехода являются ожидаемым поведением, а не автоматически утечкой.
- Последовательные MediaCodec IDs могут отражать повторные переключения и переиспользование двух слотов. По одному logcat нельзя утверждать, что все ID активны одновременно.
- Если новый ролик медленно выдаёт первый кадр, старый front остаётся активным дольше, поэтому overlap может длиться существенно дольше обычного. Это возможный источник нагрузки, который нужно сопоставить с временем Ready/swap.
- Дополнительно UDGScreen::Movie() создаёт отдельные MediaPlayer/MediaTexture для UI movies. Они могут работать одновременно с двумя Femme slots; это отдельный пул и отдельный lifecycle.

**Следующий диагностический шаг:**
1. Сопоставить строки film: ... shown after ... из DGCrumb с MediaCodec create/configure/release и BufferQueue events.
2. Установить, какой именно movie был открыт в момент падения FPS и сколько времени занимал Ready/swap.
3. Посчитать реально одновременные decoder instances, а не число уникальных ID за весь лог.
4. Сравнить standby loop без skill/UI film, переход Femme standby → action movie и отдельный UDGScreen overlay movie.
5. Не удалять double buffering и не добавлять общий decoder pool до доказательства, что именно overlap вызывает stall. Упрощение может вернуть чёрные/пустые кадры или видимый разрыв.

**Изменений Femme lifecycle пока не внесено.** Подтверждена архитектура и ожидаемый overlap; фактическое число одновременно активных Android decoder instances остаётся runtime-вопросом.

### E-023. Hidden Femme actor does not stop its media decoder

Дополнительная проверка call sites SetActorHiddenInGame() и ADGFemme::Tick():
- Femme скрывается в search flow (DGSearch.cpp: переход в search и HideSearchFam; DGScript.cpp: SearchMode_Fam / BP_Event000_FamWave).
- Эти вызовы меняют видимость Actor, но не вызывают Pause(), Close() или Stop() для текущего UMediaPlayer.
- ADGFemme::Tick() не проверяет IsHidden() и продолжает обычную обработку каждый frame. MediaPlayer также не имеет явного pause/close на скрытие.
- Следовательно, скрытый Femme потенциально продолжает декодировать standby/action movie, хотя plane не виден. Это доказанный lifecycle факт на уровне исходников; фактическое энергопотребление/нагрузка decoder в скрытом состоянии ещё не измерены.

**Ограничение применимости:** в проблемном match capture Femme явно показывается (Femme()->SetActorHiddenInGame(false) в начале Match), поэтому hidden decoding не объясняет напрямую падение FPS в этой конкретной сцене. Это отдельный оптимизационный кандидат для search/event transitions и фоновых состояний.

**Безопасное следующее действие:** runtime A/B на одной и той же скрытой Femme сцене: оставить actor hidden на 20–30 секунд и сравнить MediaCodec activity/CPU/GPU/BufferQueue с видимым standby movie. Только после проверки добавить корректную pause/resume логику с учётом двухслотового swap, hold-first-frame, looping и восстановления последнего кадра. Сейчас код не менялся.
### E-024. Video lifecycle telemetry was capped before the relevant match transition

The source contained a diagnostic blind spot:
- Femme successful swap notes used a process-wide static counter capped at the first 3 events.
- Femme no-picture timeout notes were capped at the first 8 events.
- A match can begin after those counters are exhausted, so the exact movie transition associated with a later FPS drop could be missing from the exported report.
- UI movie playback had no corresponding open/close lifecycle notes, despite using independent UMediaPlayer/UMediaTexture instances.

**Implemented diagnostic-only changes:**
- DGFemme::Open() logs each requested movie, logical player slot, loop flag and startup wait mode.
- Every successful Femme swap logs time-to-visible-frame, texture dimensions, previous slot and previous player state immediately before detaching/closing it.
- Every Femme 4-second no-picture timeout is logged; the old first-eight cap is removed.
- UDGScreen::Movie() logs UI movie open requests, image widget and loop mode.
- UDGScreen::StopMovies() logs each UI player close with image widget, elapsed screen age and player state.

These notes are written through the existing DGCrumb() path into the report's run notes and Android log. They are event-based, not per-frame, so the instrumentation does not add a per-frame sampling loop. The logs expose logical slot transitions and state, not Android MediaCodec numeric IDs; correlate them with logcat IDs and BufferQueue events by timestamp.

**No decoder policy was changed:** two-slot Femme double buffering remains intact; hidden actor playback is not paused; UI movie lifecycle and native media options are unchanged. This pass improves evidence only. Compile and device runtime verification are still required.

## E-025. UI media-player teardown fallback (2026-12-31)

**Status:** implemented; runtime/build verification pending.

The UI movie path stores each `UMediaPlayer` in an `FDGMovie` owned by `UDGScreen`. The normal `UDGUI::Close()` path explicitly calls `StopMovies()` before removing the screen. However, `UDGScreen::NativeDestruct()` previously called only `Super::NativeDestruct()`, leaving widget destruction paths that bypass `UDGUI::Close()` without an explicit media close at the widget lifecycle boundary.

**Change:** `UDGScreen::NativeDestruct()` now calls `StopMovies()` before the superclass teardown. The operation is safe on the normal close path because `StopMovies()` empties the Movies array; the second call is therefore a no-op. The change does not alter playback, decoder selection, open/reopen behavior, Femme's two-slot pipeline, or render settings.

**Expected effect:** prevent UI-owned media players from remaining open when a screen is destructed outside the normal `UDGUI::Close()` path. This is a lifecycle/stability safeguard and a possible reduction in stale decoder retention, not a proven fix for the reported 6 FPS match stall.

**Verification:** source-level call-path inspection only. No Unreal build, APK build, Actions run, or device runtime test was performed. Next device capture should verify that every `movie-ui: open` has a corresponding `movie-ui: close` on screen teardown and correlate those notes with MediaCodec release events.

## E-026. Explicit replacement of a UI movie source (2026-12-31)

**Status:** implemented; build/runtime verification pending.

The UI movie pool is keyed by `UImage*`. Calling `UDGScreen::Movie()` again for an image already in the pool reused the same `UMediaPlayer` and called `OpenFile()` for the next source without an explicit close of the previous source. The title screen does this when replacing its looping title movie with the door-opening movie. Relying on implicit source replacement leaves the teardown timing to the media backend, which is especially undesirable on Android where decoder release can be asynchronous.

**Change:** `FDGMovie` now records the currently assigned relative file. Before reusing a player for a different/opened source, `Movie()` records the previous source, age and player state, calls `Close()`, then opens the requested file. The diagnostic line is `movie-ui: replace <old> with <new> image <name> age <seconds> state <state>`. The new source is recorded after the close. Screen destruction still calls `StopMovies()` as a final cleanup.

**Scope:** this affects only UI movies managed by `UDGScreen`. It does not change Femme's independent two-player/two-texture double-buffer pipeline, visibility behavior, media format, frame rate, or rendering settings.

**Expected effect:** make UI decoder replacement explicit and improve correlation between source replacement and MediaCodec lifecycle events. It may reduce transient decoder overlap during UI movie transitions, but does not prove or claim to fix the match-scene 6 FPS stall.

**Verification:** source-level inspection only. No Unreal/APK build, Actions run, or device runtime test was performed. On-device follow-up: inspect `movie-ui: replace` and `movie-ui: close` entries alongside MediaCodec release/create events and the RHI/GPU frame-time series.

## 17. Femme visibility and decoder-state transition telemetry (2026-12-31)

A further source trace identified all relevant visibility transitions in the current gameplay flow:

- Search setup hides Femme; ShowSearchFam, HideSearchFam and the SearchMode_Fam script layer toggle actor visibility.
- Match entry explicitly makes Femme visible and starts the idle animation. Therefore hidden playback is a separate Search/event workload, not an explanation for the supplied match FPS collapse.
- PlayFam() can also change visibility based on Search mode and whether the requested animation is the MainGame idle loop. The visibility policy is script-driven, not tied to decoder lifetime.
- The two-slot player state is not exposed by actor visibility alone. Pausing/closing on hide would risk breaking predecode, standby continuity and the next visible transition.

Added low-frequency diagnostic telemetry in ADGFemme::Tick(): the first observed visibility state and every subsequent hidden/visible transition now records the current/requested movie, last shown movie, pending-swap state, front/back slot indices and each player's coarse MediaPlayer state. The log is emitted only on initial observation or a visibility transition, not every frame.

This is instrumentation only. It does not pause, stop, close, recreate or otherwise alter either decoder, and it does not claim that IsPlaying/IsReady exactly equals a live Android MediaCodec instance. Use the next report to correlate visibility transitions with film open/shown records and Android codec configure/start/stop/release events. No APK build or device runtime verification has been performed.
## 18. Per-slot Femme MediaPlayer state transitions

Visibility-only telemetry was not enough to reconstruct decoder overlap: a slot can enter/leave preparing, playing, paused or closed while Femme remains visible. Added a per-slot state transition trace in ADGFemme::Tick(). Each slot is sampled for the existing coarse UMediaPlayer state predicates, but a log line is emitted only when that state changes. The slot is tagged with the movie assigned at Open().

This makes the two-slot handoff observable: opening the back slot, its preparation/playback, swap, and closing the former front slot can be correlated with Android MediaCodec configure/start/stop/release records. The trace reports UMediaPlayer state, not a guaranteed one-to-one MediaCodec count; the platform media framework may retain/reuse codec instances asynchronously.

Sampling adds a small number of state queries per game tick and no per-frame log writes. No playback policy or texture binding was changed. Runtime/build verification remains pending.

## E-029. Skip redundant Femme pose transform updates (2026-12-31)

**Finding:** `ADGFemme::Tick()` calls `Pose()` every tick. `Pose()` previously called `SetActorLocation()` and `Plane->SetRelativeScale3D()` unconditionally, including frames where the calculated pose and scale were unchanged. This can enqueue avoidable component-transform work on the game/render path during stationary periods.

**Change:** Calculate the target scale once and call each transform setter only when the current value differs from the target by more than `KINDA_SMALL_NUMBER`. The existing position/scale formulas, animation clock, interpolation, camera-relative near pose, and update timing are unchanged.

**Expected effect:** Reduce redundant transform propagation during unchanged Femme poses. This is a low-risk CPU/render-command cleanup, not a claimed fix for the measured 6 FPS collapse; the capture showed very high RHI and GPU times, and this change does not reduce GPU shader or video-decoder workload.

**Validation status:** Source-level edit and diff inspection only. No Unreal/Android build or device benchmark has been run. Verify moving, stationary, near-camera and movie-transition poses, then compare repeated match captures. Revert if any transform drift or visual discontinuity appears.


## E-030. Avoid redundant Femme mouth material updates (2026-12-31)

**Finding:** `ADGFemme::MouthTick()` evaluated the current media time and submitted MouthTex, MouthRect and MouthOn material parameters on every actor tick, even though the mouth animation frame is driven by the movie clock (normally 24 fps). The mouth-open state itself is already rate-limited to about 12 Hz.

**Change:** Cache the last applied mouth state, movie name and mouth animation frame. Keep evaluating the movie clock so lip-sync remains tied to the media timeline, but skip material parameter writes while all three values are unchanged. MouthOff is submitted only when transitioning to a state/movie without a mouth texture or when a previously active mouth becomes unavailable.

**Expected effect:** Reduce repeated dynamic-material updates from game-tick frequency to actual mouth-frame/state changes. This is a CPU/render-command reduction candidate; it does not reduce decoder work, video texture upload cost, scene draw calls or GPU shader cost.

**Validation status:** Source-level change and repository readback only. No Android/Unreal build or device run. Verify lip-sync through movie transitions, silence/open/close thresholds, missing mouth clips and loop boundaries. The first performance milestone remains sustained 24 FPS in the gameplay field at the pinned 100% render scale.


## E-031. UI movie polling and text fitting remain per-widget-tick work (2026-12-31)

**Finding:** UDGScreen::NativeTick() performs two independent recurring workloads while a screen is active:
- Iterates every registered Fits entry and calls UDGFitText::Fit() each widget tick. Fit() measures text through Slate's font-measure service and checks wrapping/size even when the text and available geometry may be unchanged. The final SetFont call is conditional, but the measurement work itself is not cached here.
- Iterates every FDGMovie and, for each active non-looping player, queries GetDuration() and GetTime() each tick to detect the end of playback. Looping movies skip this end-detection branch.

**Interpretation:** This is a plausible Game Thread/UI overhead source when several fitted labels or non-looping UI movies are active. It is not evidence that these calls explain the match's measured 126–155 ms RHI and 46–50 ms GPU/chip values. The supplied report does not include per-scope CPU timing or the count of active Fits/UI movies during the low-FPS interval.

**Safety decision:** No polling interval or Fit cache was changed in this pass. Throttling media end detection could delay script callbacks or alter transition timing; caching text fitting without tracking text, font, scale and geometry invalidation could leave stale layout. First collect active counts and scoped accumulated time, then optimize only the path shown to matter. Keep media end callbacks and visual layout behavior unchanged until that evidence exists.

**Next checks:**
1. Record peak/average Fits.Num() and active non-looping UI movie count during a match, without per-frame log spam.
2. Measure aggregate time spent in Fit and media end polling over fixed windows, using the existing performance reporting path or a narrowly scoped accumulator.
3. Check whether these widgets are active during the actual gameplay capture, rather than only title/search/transition screens.
4. Separately inspect the match render workload because current RHI/GPU values point to a potentially dominant render-side cost.

**Validation:** Source inspection only. No source behavior changed; no build or device benchmark was run.


## E-032. Add bounded aggregate timing for UI fitting and movie end polling (2026-12-31)

**Status:** diagnostic instrumentation implemented; build/runtime verification pending.

Following E-031, added a 10-second aggregate timing window inside UDGScreen::NativeTick():
- Measures total time spent in the existing UDGFitText::Fit() pass and counts only valid fitted widgets.
- Measures the existing UI movie end-detection loop and counts active non-looping media players that require GetDuration()/GetTime() polling.
- Reports average microseconds per valid Fit call, average microseconds per active media poll, and peak per-screen counts through one DGCrumb line per window.
- Does not log per widget or per frame, change polling cadence, alter callback timing, or change text layout behavior.

**Interpretation limits:** The timing includes loop/iteration overhead and is an aggregate across UDGScreen instances. The reported peak counts are per-screen values, not a sum across all screens. A low average does not exclude rare spikes; the next iteration can add a maximum window cost only if the first capture shows it is needed. The measurement itself adds a few platform-clock reads per screen tick and should be considered when interpreting very small values.

**Expected report line:** `ui-tick: fits avg ... us/call peak ...; media-end avg ... us/active-poll peak ...; windows ... s`.

**Next validation:** Build the Android target, run the same match scenario, export a report, and inspect whether these values are large enough to matter relative to Game/Render/RHI/GPU frame times. Do not throttle media polling or cache layout until the measurement demonstrates a material cost. This instrumentation does not target GPU/RHI cost and is not expected to produce an FPS gain by itself.


## E-033. Preserve visual quality while pursuing the 24 FPS milestone (2026-12-31)

**User requirement / project constraint:** Performance work must not turn the image into a visibly degraded low-quality mode. The 24 FPS target remains at 100% render scale and must preserve the intended scene presentation.

**Explicit no-go shortcuts:**
- No blanket reduction of ScreenPercentage or dynamic resolution to meet the number.
- No blanket shadow-quality/resolution reduction, shadow disabling, HDR disabling, or deferred-to-forward switch without a scene-specific correctness and image-quality comparison.
- No removal or simplification of the cel/screen shading path, CustomDepth data, material features, video resolution, texture resolution, or animation fidelity as an unmeasured shortcut.
- No device-wide/system-driver replacement.

**Allowed optimization direction:** Remove redundant CPU work and render submissions; reduce avoidable synchronization and resource transitions; reuse stable resources; avoid invisible/off-screen work only where visibility and lifecycle semantics are proven; reduce duplicated passes or overdraw only when the resulting image is equivalent. Any visual change must be captured in a same-camera A/B and reviewed for edges, gradients, shadows, reflections, cel shading, transparency, and video composition.

**Relevant source observations:**
- AndroidEngine.ini pins render scale at 100%, deferred mobile shading, HDR, CustomDepth=3, shadow quality 3 and 1024 shadow limits. These are treated as the quality baseline, not knobs to lower by default.
- ADGFemme uses a two-player/two-texture handoff for video continuity. Its plane disables cast shadows but uses CustomDepth and a dynamic movie material. Its tick continues pose and mouth updates; the actor's hidden state is logged but does not currently pause media playback. Do not pause or reduce video quality without proving that the relevant hidden state occurs in the measured match window and that resume/transition behavior remains seamless.
- ADGFirefly is an instanced effect with CPU-side particle/trail simulation and per-instance custom data/transforms. Its code sets CastShadow(false), so it is not an obvious shadow-map contributor. Its activity is event-driven around Femme disappearance; its cost must be measured in the exact match capture before changing effect density or appearance.

**Validation gate for any proposed visual optimization:** Keep a reference capture and candidate capture at the same camera, scene state, 100% render scale and device thermal state. Compare image composition and material behavior as well as frame-time distribution. A faster but visibly worse image does not pass this milestone.


## E-034. Match tick and scene-render workload review (2026-12-31)

**Scope:** Follow-up source inspection of the gameplay tick, match actors, shadow policy and the instanced Firefly effect. This is a source audit, not a measured profile.

**Findings:**
- `UDGDirector::Tick()` runs the scene task scheduler, Femme voice-level update, fade/shade/wall effects, glass-number sway, active tweens, soft overlays, candle/search updates and camera update. Several paths are conditional or naturally empty outside their owning scene, but the main function itself is active every frame. There is currently no per-scope timing that separates these costs.
- `NumberSway()` updates up to three glass rings and three number sprites while those actors exist. The setters are part of the intended animation; this is bounded work and not a convincing explanation for a 126–155 ms RHI interval.
- `ADGBoard::Tick()` continuously updates board motion, eye/halo material parameters, two liquid simulations and bubble instances. Each liquid simulation uses a bounded integration count (normally a small number at normal frame times, capped at 48 after a long hitch); bubbles are capped at 48 per tube. The board is explicitly shown on match entry, so hidden-board short-circuiting would not address the main gameplay window. No visual or cadence change is justified without timing evidence.
- `ADGFirefly::Tick()` simulates active flies/trails on CPU and uploads instance transforms plus four custom-data floats per live instance. It disables cast shadows. New flies/trails are event-driven and the actor destroys itself after the remaining particles expire. This is a plausible short-lived CPU/upload cost around Femme disappearance, not a proven persistent match bottleneck.
- `PhoneShadows()` already applies a quality-tier policy when scene light layers change: it keeps a limited number of spotlight shadows at lower tiers, while the highest tier retains all originally shadow-casting visible spotlights. At the lowest tier it also disables shadows on static-mesh actors. This is not a per-frame operation. Changing the policy now would be a visual-quality tradeoff, so it remains untouched.
- The match render baseline still includes deferred shading, HDR, CustomDepth and the configured shadow path. Source inspection alone cannot identify which render pass dominates on Mali-G52 MC2.

**Decision:** No runtime code was changed. Do not optimize the board, reduce Firefly density, alter spotlight shadow limits, or bypass scene tick work based only on code shape. The current report points to render-side pressure, but the next useful evidence must distinguish shadow/deferred/custom-depth/HDR cost from video texture upload and synchronization.

**Next measurement work:**
1. Add only narrowly scoped aggregate timing around match-only subsystems if the existing device capture cannot isolate them; avoid per-frame logging.
2. Correlate Firefly spawn/stop lifetime with frame-time spikes and MediaCodec/BufferQueue records.
3. Obtain render-thread/GPU pass evidence for the same gameplay camera and quality settings. Keep 100% render scale and compare same-camera captures.
4. Only change a subsystem when its measured cost is material and a behavior/visual regression check can be defined.

**Validation:** Source inspection only. No Android build, device run, FPS gain or visual change is claimed.


## E-035. Avoid redundant steady-state wall material writes (2026-12-31)

**Finding:** `UDGDirector::WallGlow()` runs from the director's per-frame tick. Outside the brief bottle-selection pulse (`bWallLoop == false`), its scalar multiplier is always exactly 1, but the code previously submitted the same vector parameter to every valid wall dynamic material instance on every frame. This repeated parameter write had no visual effect after the first identical value.

**Change:** Added `WallAppliedK` state to the director. `WallGlow()` now writes the parameter only when the multiplier differs from the last applied value. It resets the cache when the tracked wall material set is invalidated. During the animated half-second pulse, the multiplier still changes each tick and the existing per-frame animation updates are preserved. When the pulse ends, the final steady value is written once.

**Scope and limits:** This removes redundant dynamic material parameter submissions in the steady state. It does not reduce draw calls, shader complexity, texture bandwidth, shadow cost or the active animated pulse. Expected gain is limited to CPU/render-state update overhead and must be measured on device; no FPS gain is claimed.

**Regression checks:** Compare bottle wall appearance at idle, during selection pulse, after pulse completion, after repeated bottle-selection cycles, and after returning to a match from transitions. Verify no stale multiplier after wall material recreation. Android compile and device A/B remain pending.


## E-036. Cache unchanged drunk post-process scalar parameters (2026-12-31)

**Finding:** `UDGDirector::Camera()` recalculates and submits nine scalar parameters to the `M_DG_Drunk` dynamic post-process material every tick. Several values become steady after the existing fades/interpolation settle, but the code continued to call `SetScalarParameterValue()` for every value on every frame. Source search found the parameter writes in this camera path; no other native writer for this dynamic material was found.

**Change:** Added a native `TMap<FName, float>` cache owned by the director. The local parameter setter now submits a value only when it differs exactly from the last value applied. The cache is reset when the dynamic material instance is created. Existing interpolation, level calculations, parameter names/values, and the explicit `!Mod.bDrunk` overrides are unchanged; overrides pass through the same cache and therefore still apply when the requested value changes.

**Scope and limits:** This targets CPU-side dynamic material parameter submissions after values settle. It does not remove the post-process pass, change shader work, alter blendable activation, or change any visual parameter values. During active fades/waves, changing values are still submitted as before. No FPS gain is claimed.

**Regression checks:** Compare level transitions, intoxication wave ramp, scene entry/exit, search frost/lose states, debug `DGFxOff=drunk`, and changes in `Mod.NoiseAdd`. Confirm that all parameter changes reach the material and that the image matches the uncached path. Android compile and device A/B remain pending.


## E-037. Skip unchanged frost post-process parameter writes (2026-12-31)

**Finding:** The camera tick computes the search-room frost amount from the Walker eye position and previously submitted the resulting scalar to the `M_DG_Frost` dynamic material every frame, including frames where the player remained at the same position and the amount was unchanged. This is a redundant parameter submission, not evidence that the frost shader/pass itself is expensive.

**Change:** Added a last-applied `FrostAppliedAmount` value to the director. The frost material setter now runs only when the computed amount changes. The cache is invalidated when the dynamic material instance is created, ensuring the first value is always applied. `FrostWas` is still assigned every tick, so blendable activation and existing search-state logic are unchanged.

**Scope and limits:** This only removes identical scalar parameter writes in steady or stationary search states. It does not change the frost amount formula, material blend weight, shader, camera, or image quality. Moving through the frost boundary continues to submit each changed value. No FPS gain is claimed.

**Regression checks:** Verify search entry/exit, stationary positions inside/outside the frost volume, slow movement across each boundary, search win/loss transitions, material recreation and `FrostWas`-driven blendable activation. Android compile and device A/B remain pending.


## E-038. Cache unchanged cel/fog post-process parameters (2026-12-31)

**Finding:** The camera tick previously submitted six parameters to every discovered `M_DG_Cel` dynamic material instance every frame: `Gain`, `Cel`, `FogH`, `FogHalf`, `FogDist` and `FogCol`. Most values are constant within a scene; `Gain` changes during the existing two-second level-look fade and then settles. The repeated steady-state submissions are redundant.

**Change:** Added a director-owned last-applied cache for the six values. Each material parameter is submitted only when its computed value changes. The cache is invalidated when a tracked Cel material becomes invalid or the list is rebuilt, so newly discovered material instances receive the full current parameter set. The existing calculations, fade, cel toggle, fog values and material blendables are unchanged.

**Scope and limits:** This reduces CPU-side dynamic material parameter writes after values settle. It does not change cel shading, fog appearance, post-process blend weights, shader complexity or render passes. `Gain` continues updating throughout the original fade. No FPS gain is claimed.

**Regression checks:** Compare level 1–4 entry and fade, `Mod.bCel` toggles, all FogNow variants, `Mod.bFog` toggles, search win/loss transitions, material invalidation/re-discovery and same-camera image output. Android compile and device A/B remain pending.


## E-039. Aggregate camera/post-process CPU timing (2026-12-31)

**Finding:** Existing performance reporting exposes whole-frame, Game, Render, RHI and GPU averages, while E-032 measures selected UI work. It does not isolate the cost of `UDGDirector::Camera()`, which performs camera transforms, post-process state calculation and dynamic material parameter handling every tick. This leaves uncertainty about whether the recent parameter-write cleanups affect meaningful Game Thread time.

**Change:** Added a low-frequency aggregate timer around the existing `UDGDirector::Camera()` body. It records average microseconds per call, peak single-call milliseconds, call count and window duration, then emits one `camera-tick` log line per approximately ten seconds through the existing `DGCrumb` path. It does not log each frame or change camera/post-process behavior.

**Scope and limits:** This is Game Thread wall-clock time for the complete Camera function, not GPU time and not a per-pass renderer profile. It includes dynamic material parameter handling and the existing post-process bookkeeping. It cannot by itself separate GPU execution, RHI waits or MediaCodec synchronization. A small timing overhead is added by the aggregate clock reads.

**Validation:** Source diff reviewed. Android compile and device log verification remain pending. On-device captures should compare camera average/peak against whole-frame Game time in the same gameplay window.


## E-040. Femme MediaPlayer overlap telemetry (no playback changes)

**Файл:** `Player/Source/DrunkenGoddess/DGFemme.cpp`.

**Наблюдение:** Femme использует два MediaPlayer/MediaTexture для бесшовной смены роликов. В переходе старый front и новый back могут кратковременно пересекаться по состояниям декодера. Скрытие актора само по себе не останавливает воспроизведение. Ранее в логах устройства наблюдались несколько MediaCodec decoder instances и большой BufferQueue backlog, но связь с игровым падением FPS не была доказана.

**Изменение:** добавлена агрегированная строка `media-tick` с интервалом около 10 секунд. Она сообщает среднее количество слотов в состояниях playing/preparing/paused/ready, процент тиков с Femme hidden, pending-переходом и loop-воспроизведением, а также число samples и длительность окна. Состояния берутся из уже существующего опроса MediaPlayer.

**Инварианты:** не меняются OpenFile/Close/Play/Pause/Seek, смена front/back, длительность/частота воспроизведения, видимость, текстуры, разрешение видео и качество изображения. Нет дополнительных MediaPlayer запросов на каждом кадре, только подсчёт уже полученных состояний и один таймер окна.

**Ограничения:** это телеметрия состояния плееров, а не прямое число аппаратных декодеров и не измерение времени MediaCodec/GLES texture upload. Для вывода о причине FPS нужны синхронные логи `media-tick`, `speed`, MediaCodec и BufferQueue в одном прогоне.

**Проверки:** diff и контрольная повторная загрузка файла; компиляция UE/Android и device A/B не выполнялись в этой сессии. Runtime-эффект и накладные расходы ещё не измерены.


## E-041. Firefly CPU/instance workload telemetry (no visual changes)

**Файл:** `Player/Source/DrunkenGoddess/DGFirefly.cpp`.

**Наблюдение:** эффект симулирует Flies и Trail на CPU, вычисляет Curl field, а затем обновляет transforms и custom instance data через InstancedStaticMesh. Эффект событийный, поэтому его вклад в обычный игровой кадр не установлен.

**Изменение:** добавлено измерение CPU wall time участка симуляции и обновления инстансов. Раз в ~10 секунд выводится `firefly-tick`: средняя и пиковая длительность в микросекундах, среднее число Flies/Trail/выделенных инстансов, доля samples с генерацией новых частиц и число samples. Учитываются успешные проходы, дошедшие до BatchUpdateInstancesTransforms.

**Инварианты:** формулы частиц, частота появления, lifetime, Curl, случайность, размер/яркость/альфа, материал, сортировка, тени и BatchUpdateInstancesTransforms не меняются. Никакие частицы не удаляются и не прореживаются.

**Ограничения:** это CPU wall time Game Thread участка Tick, не GPU cost и не время рендера прозрачных инстансов. Early return до BatchUpdate не попадает в агрегат. Показатель Instance count включает зарезервированные невидимые инстансы, которые компонент сохраняет на high-water mark.

**Проверки:** diff и повторное чтение файла; компиляция UE/Android и device A/B не выполнялись. Runtime-стоимость и корреляция с frame-time ожидают тестового прогона.


## E-042. Измерить нагрузку ADGSprite Tick

**Наблюдение по исходникам:** каждый созданный `ADGSprite` постоянно имеет включённый Actor Tick. Даже статичный спрайт каждый кадр проходит `Super::Tick` и увеличивает `Clock`; активные ветви дополнительно выполняют движение, масштабирование, fade, camera-facing, bobbing или выбор кадра анимации. Само наличие Tick у статичного объекта не доказывает существенную нагрузку: нужны количество акторов и доля активных состояний в реальном игровом поле.

**Изменение:** добавлена агрегированная строка `sprite-tick` примерно раз в 10 секунд: actor-ticks/s, доля tick-вызовов с активным move/scale/fade/animation/facing/bob и среднее число plane-компонентов на tick. Лог использует существующий `DGCrumb`; per-frame логирования нет.

**Ограничения:** это счётчики вызовов/состояний, а не таймер CPU и не GPU-профиль. Значения являются долями tick-вызовов, не количеством уникальных акторов. Поведение спрайтов, частота Tick, анимация, transforms, материалы и качество изображения не менялись.

**Следующий шаг:** получить `sprite-tick` в обычном игровом поле и во время анимаций/событий. Если большая доля tick-вызовов приходится на статичные спрайты, отдельно оценить безопасное отключение Tick для покоящихся объектов с явным повторным включением во всех API, запускающих движение/fade/animation/facing/bob. Не менять публичные поля и lifecycle до проверки всех call sites.


## E-043. Не отправлять неизменившийся camera-facing transform

**Наблюдение:** `ADGSprite::Tick()` пересчитывал ориентацию каждого `bFaceCamera` спрайта и безусловно вызывал `SetActorRotation()` каждый кадр. Для неподвижного спрайта и неподвижной камеры это повторная отправка того же actor transform. В поисковой сцене есть camera-facing метки и объекты; их фактическое количество и CPU-вклад должны быть подтверждены runtime-логом.

**Изменение:** вычисляется тот же целевой `FRotator`, но `SetActorRotation()` вызывается только если текущая ориентация отличается более чем на 0.01 градуса. Формулы ориентации, camera-facing режимы и Tilt не менялись. Порог находится ниже визуально значимого угла; при реальном движении камеры обновление продолжает происходить.

**Проверка:** статический анализ diff; сборка Unreal и device A/B не запускались. Не заявляется измеренный прирост FPS. Проверить поворот камеры, полностью face-camera объекты, наклонённые метки, переходы поиска и движение самого спрайта.


## E-044. Skip duplicate sprite tint submissions

**Status:** source change committed; build/device verification pending.

The sprite `Look()` path can be called repeatedly with the same effective tint (for example, overlapping setup/update paths). It previously submitted the identical `Tint` vector to every dynamic material on every call. Added a per-actor last-applied effective-colour cache. The setter is skipped only when the exact RGBA value is unchanged.

The cache is invalidated when a new plane/material is created, when `Solid()` replaces material instances, and when `Effect()` installs its effect material. Fade still writes every frame while opacity changes; colour changes still propagate immediately. Null material pointers are safely skipped. No texture, shader, draw-call, animation, shadow, render-scale or visual-quality policy changed.

This is a narrow reduction in redundant CPU-side material parameter submissions. It does not reduce GPU shader work or per-frame fade updates. Verify sprite setup, multi-plane numbers, Solid conversion, Effect materials, Tint changes and Fade completion on an Android build. No FPS gain is claimed before device A/B measurement.


## E-045. Skip invisible glass-number transform submissions

**Status:** source change committed; build/device verification pending.

During the match, `UDGDirector::NumberSway()` advanced the sway phase and submitted location/rotation updates for all valid glass-number sprites, including numbers hidden because their glass was removed, taken, or not currently eligible for display. The phase update is retained for every valid pair, but transform setters are now skipped while the number actor is hidden. A shared pose helper applies the original location/rotation formula.

When `GlassLook()` makes a number visible, it immediately applies the current sway pose after its scale is set. This avoids a stale first visible frame while preserving continuous sway phase. Visible numbers retain the original per-frame motion and scale-dependent offset. No material, animation, shadow, texture, render-scale or quality setting changed.

Validate hidden-to-visible transitions, taken/removed glasses, labels/events, hot-number scaling and repeated rounds. No FPS gain is claimed before device A/B. The change only removes transform submissions for currently invisible actors; it does not reduce visible glass animation work.

## E-046. Aggregate ADGBoard tick cost and hidden-state workload (2026-12-31)

**Finding:** `ADGBoard::Tick()` continues to update the board transform, separate board-part actors, eye/halo state, both liquid simulations and bubble components while the board is hidden. Hidden-state handling already snaps the liquid simulation and clears bubbles, but the full per-frame path still runs. This is a plausible source of avoidable Game Thread and render-state submissions outside visible gameplay; its actual cost is not known.

**Change:** Added a low-frequency `board-tick` aggregate record around the existing Tick body. It reports average and peak CPU wall time, percentage of calls made while hidden, average active bubble count, average board-part count, sample count and window duration. The record is emitted about every ten seconds through `DGCrumb`; no per-frame logging was added.

**Invariants:** No board movement, eye/halo animation, liquid simulation, bubble lifecycle, material parameters, actor visibility, sound, render quality or update cadence was changed. The instrumentation only reads counters already owned by the board and times the existing Tick body.

**Limitations:** CPU wall time is not GPU cost. Average bubbles and parts are workload indicators, not direct draw-call or render-thread measurements. Hidden calls include the work needed to maintain hidden-state transitions; do not skip the hidden path until captures prove it is costly and the reveal/tilt/glow/shake lifecycle can be preserved.

**Validation:** Source update committed and refetched. No Unreal/Android build or device capture has been run; no FPS gain is claimed. Next, capture `board-tick` together with `speed` during visible match, hidden menus/search and board show/hide transitions. Only consider an early-out or reduced hidden updates if measured cost is material and state continuity is demonstrated.


## 9. E-047 — инвентаризация существующих runtime profiling hooks (2026-12-31)

**Статус:** исходниковый аудит выполнен; runtime capture и расширение метрик не выполнялись.

### Найденный действующий путь

- `DGCrumb.cpp` подписан на `FCoreDelegates::OnEndFrame`. Для кадров с `0 < FApp::GetDeltaTime() < 1` агрегируются delta time, Game Thread (`GGameThreadTime`), Render Thread (`GRenderThreadTime`), RHI Thread (`GRHIThreadTime`) и `RHIGetGPUFrameCycles(0)`.
- Периодический ticker раз в 10 секунд пишет `speed` и `memory`. Кнопка test menu → Report → Save a report now вызывает `DGReportNow()`, пишет текущие агрегаты и просит Android Activity экспортировать `Downloads/RefluxPlayer-report.txt`.
- `PerfSay()` выдаёт средний FPS за окно, максимальный frame delta, процент кадров медленнее 25 FPS, средние Game/Render/RHI/GPU ms, текущее значение `r.ScreenPercentage` и размер viewport.
- `Memory()` выдаёт Unreal `FPlatformMemoryStats`: UsedPhysical, PeakUsedPhysical, AvailablePhysical, TotalPhysical и статистику картинок FDGAssets. Это не RSS/PSS и не per-process Android memory breakdown.
- Отдельные агрегаты `ui-tick`, `camera-tick`, `media-tick`, `firefly-tick`, `sprite-tick` и `board-tick` уже добавлены в соответствующие исходники в E-032/E-039–E-046. Их временные окна нужно сопоставлять с тем же `speed` окном, учитывая границы/порядок сброса агрегаторов.

### Ограничения, важные для baseline

1. Текущий `speed` не считает p50/p95/p99: хранятся сумма delta, максимум и число кадров выше 40 ms. Для целевого критерия p95/p99 потребуется расширение профайлера или внешний Perfetto/AGI capture.
2. GPU time складывается без отдельного счётчика доступности. Нулевой `RHIGetGPUFrameCycles(0)` входит в среднее как ноль; поэтому среднее `chip` может быть занижено и не доказывает нулевую GPU-нагрузку. Нужно отдельно учитывать число валидных GPU samples и не смешивать unavailable с нулевой длительностью.
3. Game/Render/RHI/GPU значения — агрегированные средние за окно; они не дают распределение frame-time и не заменяют трассу очередей/синхронизации.
4. `DGReportNow()` вызывает `PerfSay()`, который сбрасывает накопитель `GPerf`. Снимать отдельный report в конце каждого 30-секундного окна; не нажимать кнопку внутри окна, которое нужно сохранить целиком.
5. В исходниках нет доказательства фактических EGL vendor/renderer/version/extensions или EGL surface config на устройстве. Строка `GDynamicRHI->GetName()` и adapter/driver fields описывают RHI/адаптер, но сами по себе не заменяют `glGetString()` / `eglQueryString()` и surface attributes.
6. Значение `r.ScreenPercentage` в отчёте читается из CVar, а размер viewport — из GameViewport. Это не подтверждает физический размер EGL surface и не доказывает фактический размер внутренних render targets.

### Порядок применения Android render config

Исходники подтверждают, что `DefaultEngine.ini` содержит общие Renderer/AndroidRuntimeSettings, а `Android/AndroidEngine.ini` содержит Android-specific overrides, включая `r.ScreenPercentage=100`, deferred shading, HDR, CustomDepth и GPUScene upload. Точный итоговый config после Unreal config hierarchy/command line/device profile не записывается текущим report; runtime CVar dump необходим. Не выводить фактическое значение только из одного ini-файла.

### Вывод и следующий шаг

Существующий sampler достаточен для первого грубого сравнения FPS и средних потоковых времён; второй per-frame sampler сейчас не нужен. Следующий безопасный шаг — получить один report с целевого Redmi 14C в GLES и внешний/Android system trace для EGL/GLES strings, RSS/PSS, MediaCodec и BufferQueue. Затем решить, расширять ли sampler percentile/GPU-valid counters, не добавляя постоянный per-frame logging.


## 10. E-048 — Android config и Java/UPL surface telemetry audit (2026-12-31)

**Статус:** source-level audit завершён; runtime EGL capture не выполнялся.

### Проверенные файлы и факты

- `Player/Config/Android/AndroidEngine.ini`: Android renderer config фиксирует mobile deferred shading (`r.Mobile.ShadingPath=1`), framebuffer fetch off, mobile AA, movable spotlight shadows, Mobile HDR, CustomDepth=3 и native render scale `r.ScreenPercentage=100`. Также задан `r.GPUScene.UploadEveryFrame=1`; комментарий в файле связывает это с исправлением Adreno 619 position corruption. Это настройка общего Android конфига, а не Mali-специфичная оптимизация; менять её без A/B и проверки корректности нельзя.
- `Player/Config/DefaultDeviceProfiles.ini`: `Electra.AndroidUseGpuOutputPath=1` назначается только Adreno профилям. Комментарий прямо предупреждает о пропаже Femme/crash на Mali и PowerVR. Не переносить этот путь на Redmi 14C/Mali-G52.
- `Player/Tools/package_android.sh`: сборка запускается через UE 5.8 RunUAT, Android ASTC, использует NDK 27.2.12479018 и JDK 21 из локального macOS Android install; лог сохраняется в `Player/Saved/package_android.log`. Это подтверждает ожидаемую сборочную конфигурацию скрипта, но не конкретную среду ранее собранного APK.
- `Player/Build/Android/src/com/refluxplayer/app`: кастомные Java файлы относятся к downloader/OBB; отдельного пользовательского Activity/GL surface telemetry класса в этой директории нет. `DownloaderActivity.java` наследуется от Epic `GameActivity`, но не содержит собственного EGL/GLES surface inspection.
- В доступном Android-specific source/config пути не найден проектный вызов `eglQueryString`, `eglGetConfigAttrib`, `glGetString` или `ANativeWindow_getFormat`. Значит, текущий проектный report не фиксирует фактический EGL vendor/renderer/version/extensions, EGLConfig attributes или native window pixel format.

### Вывод

Не добавлять EGL probes в downloader activity: это не основной runtime GameActivity и может вообще не покрыть игровой surface. Следующий корректный путь — использовать Android/UE runtime hook, который исполняется после создания основного GLES context и на том же GL thread, либо собрать device-side диагностический capture без изменения игрового рендера. При внедрении логировать только один раз на context creation/context recreation, а не каждый кадр. Не менять текущие Android rendering CVars в рамках диагностики.

### Runtime capture checklist

- `GL_VENDOR`, `GL_RENDERER`, `GL_VERSION`, `GL_EXTENSIONS` через `glGetString` в current context.
- `EGL_VENDOR`, `EGL_VERSION`, `EGL_EXTENSIONS` через `eglQueryString(display, ...)`.
- EGLConfig: red/green/blue/alpha/depth/stencil sizes, config caveat, surface/renderable type, native visual ID.
- Android native window format и фактические dimensions при создании/изменении surface.
- Повторить логирование после context loss/recreation; записать выбранный RHI и активный device profile.

## 11. E-049 — воспроизводимый baseline по FrameTimeline

Проблема до изменения: в DGCrumb.cpp функция PerfSay сбрасывает агрегаты примерно
каждые 10 с и при ручном отчёте. Из трёх средних нельзя восстановить p95 или p99
за 30 с. Для Android 12+ с FrameTimeline выбрана внешняя проверка интервалов
показа кадров одного слоя через Perfetto SQL. Она позволяет увидеть задержки
презентации без изменения приложения. Это отдельная метрика от FApp delta и GPU time.

### Протокол P0 для Redmi 14C

Одна Development ARM64 ASTC сборка на Mac по Player/README.md (после сборки
импортёра из Player запустить `Tools/package_android.sh Development`).
Сохранить локально git SHA, состояние дерева до сборки, SHA-256 APK,
версии UE, SDK/build-tools, NDK, JDK и Saved/package_android.log.
Проверить фактический OpenGL по `start: engine ready`, зафиксировать Swappy,
лимит FPS, частоту дисплея, профиль, температуру, настройки и viewport.
Масштаб 100%, без адаптации. При изменении настроек повторить серию.
Не удалять данные игры. Сценарии запускать с одной копией сохранения.

| Сценарий | Начало и действия | Что записать |
|---|---|---|
| Холодный старт процесса | Закрыть приложение через force-stop, запустить с уже готовым пакетом | Время до первого кадра и доступного меню, компиляция шейдеров, память |
| Комната | От выбора продолжения до появления управления, затем неподвижная камера у входа | Загрузка, RSS/PSS, контроль без видео только при подтверждённом отсутствии playback |
| Диалог | Одинаковая первая реплика Femme, без пропуска | Видимость, губы, смена слотов, задержка первого кадра |
| Видео | Один и тот же ролик с начала до конца без ввода | Open/shown/close, MediaCodec, BufferQueue, чёрные кадры |
| Матч | Первый уровень, первый раунд, первый ход игрока до выбора стакана, стандартная камера без ввода | Основной замер, видимость поля, Femme и эффектов |
| Переходы | Три раза повторить вход из комнаты в матч и возврат из того же сохранения | Время и память после каждого перехода, материалы |
| Возврат | В матче Home на 10 с, вернуться через список приложений, три раза | Восстановление поверхности, видео, звука, управления |
| Длительный прогон | 30 минут на том же поле, каждые 5 минут записать состояние | Нагрев, частоты, память и дрейф FPS |

Для устойчивых состояний комнаты и матча прогреть сцену 30 с, затем три
отдельные записи без меню и ввода. Короткие сцены и переходы оценивать отдельно.
Запустить непрерывный `adb logcat -v epoch` до старта процесса, сохранить локально.
До и после окна выполнить `adb shell dumpsys meminfo com.refluxplayer.app`
и `adb shell dumpsys thermalservice`. Для каждой записи выбрать новое имя файла
и выполнить с компьютера из корня проекта (Android 12+, источник FrameTimeline):

```sh
adb shell perfetto --txt -c - -o /data/misc/perfetto-traces/reflux.pftrace <<'EOF_CONFIG'
buffers { size_kb: 32768 fill_policy: RING_BUFFER }
data_sources { config { name: "android.surfaceflinger.frametimeline" } }
duration_ms: 35000
EOF_CONFIG
adb pull /data/misc/perfetto-traces/reflux.pftrace /tmp/match-1.pftrace
trace_processor_shell -q Player/Tools/android_frames.sql /tmp/match-1.pftrace
```

После записи сохранить Report через PageLook. Сопоставить время начала записи
с logcat, строки speed, memory, ui/camera/media/firefly/sprite/board-tick и
события кодеков. Окна агрегатов могут пересекать границы трассы. Сырые отчёты,
трассы и личные данные в git не включать.

SQL считает уникальные презентации за [2, 32) с от начала трассы отдельно для
каждой пары процесс/слой. Выбрать основной игровой SurfaceView вручную.
Интервал относится к завершающему его показу, включая предыдущий кадр до окна.
Перцентили по ближайшему рангу вверх. Проверить края окна и потери данных в
Perfetto. При bracketed=0, пустом результате, смене слоя, пропусках трассировки
или неизвестных типах показа результат не принимать. Не суммировать слои.
Для каждого повтора записать SHA, сцену, слой, FPS, p50/p95/p99/max (мс),
Game/Render/RHI/GPU (недоступное помечать н/д), PSS/RSS, нагрев и дефекты.
Ориентир каждого прогона матча ≥24 FPS и p95 ≤41,67 мс. Презентации проверять
отдельно от времени кадра движка, не выводить GPU time из этих интервалов.

Проверено локально: два теста SQLite на искусственных строках FrameTimeline
(`python3 Player/Tools/test_android_frames.py`), check_clean.py — 324, ошибок 0.
В Linux нет UE/RunUAT, APK и подключённого устройства. Загрузка бинарника
Perfetto вернула HTTP 403. Запрос в Trace Processor, команды adb и реальные
результаты пока не проверены.

## 12. E-050 — план GitHub Actions для Android ARM64

**Решение.** Переиспользовать упаковку на выделенном self-hosted Mac с уже
установленным лицензированным UE 5.8 и поддержкой Android. Доступность такого
runner пока не подтверждена. Сначала проверить его наличие и стоимость.
Платные ресурсы и расширение прав требуют отдельного согласования.
На этапе исследования достаточно статической проверки. Workflow не создан,
сборки и Actions не запускались.

Проверены локальный HEAD `a1912d2` и `origin/main` `8c6a8f6`. Разница между
коммитами ограничена AGENTS.md. Существующий .github/workflows/native-libs.yml
компилирует Windows x64 DLL через MSVC. Его запуск для Android бесполезен.
Цель CI — только Player/RefluxPlayer.uproject, без оригинальной игры, пользовательских
паков, сохранений и запуска импорта. Заглушки уже в репозитории.

### Что требуется на каждом этапе

| Этап | Минимум | Результат |
|---|---|---|
| Проверка исходников | Git с SHA-256, Bash, Zsh, Python 3 со стандартной библиотекой | Синтаксис скриптов, проверка конфигов, UPL, чистоты и версии |
| Подготовка библиотек только при отсутствии проверенного комплекта | .NET 10 SDK с совместимым ILLink, NuGet и пакетами NativeAOT для linux-bionic-arm64, CUE4Parse 1.2.2.202612, Android NDK 27.2.12479018 | Три ARM64 ELF в Player/Build/RefluxLibs |
| Упаковка с готовыми библиотеками | macOS с совместимыми Xcode/CLI tools, UE 5.8 Android, RunUAT, UnrealPak, штатная среда .NET для UAT/UBT, JDK 21, Android SDK с платформой 36, Build Tools, NDK 27.2.12479018, зависимости Gradle, Zsh, Python 3, unzip, gzip, системные BSD-утилиты | Один APK, локальные символы, журнал |
| Проверка APK | llvm-readelf из NDK, aapt или aapt2, apksigner, unzip, UnrealPak, check_clean.py | Проверены ABI, манифест, подпись, содержимое и контрольная сумма |

Min SDK 29 и target SDK 36 заданы проектом. Точные версии Build Tools,
compile SDK, Xcode и патч UE снять с рабочего Mac и зафиксировать до запуска.
Отдельный системный Gradle, CMake, сборка движка и повторная генерация заглушек
в существующих командах не требуются. SDK .NET 10 для импортёра можно исключить
из задания упаковки при наличии проверенных библиотек.

### Цепочка и минимальные изменения

1. Из корня `tools/build_android.sh Player/Build/RefluxLibs` вызывает
   `native/build.sh android` для ASTC (встроенный astcenc, NEON, C++17) и
   видео (NDK mediandk и log), затем dotnet publish Release NativeAOT Shared.
   Importer/AotPatch.targets сам запускает AotRoots и AotPatch. Проверить
   разрешённую версию ILLink после restore в изолированном кэше. В
   tools/AotPatch/AotPatch.csproj путь к Mono.Cecil жёстко содержит 10.0.14,
   а локальный SDK 10.0.405 объявляет ILLink 10.0.16 для net10.0. Это риск
   чистой сборки. Выбрать и закрепить совместимый SDK либо отдельным изменением
   получать путь из реально восстановленного пакета. Обычный dotnet build
   этот путь не проверяет. Случайное наличие старого пакета в кэше скрывает риск.
2. DrunkenGoddess.Build.cs регистрирует DrunkenGoddess_UPL.xml. Для arm64-v8a
   он копирует libRefluxImporter.so, libreflux_astc.so и libreflux_video.so.
   До cook проверить три имени, ELF64/AArch64, хеши и происхождение. UPL также
   правит копии ElectraTextureSample.java и ElectraDecoderVideoH264.java на
   этапе Gradle preBuild. Сверить шаблоны с установленной UE, включая наличие
   обоих файлов. При несовпадении остановиться до дорогой упаковки.
3. Использовать один источник путей. На стандартном Mac достаточно выставить
   UE и ANDROID_NDK_HOME точно на NDK упаковщика. Оба Bash-скрипта иначе
   выбирают последнюю строку списка NDK. Упаковщик переопределяет SDK, NDK и
   JAVA_HOME внутри скрипта. Для нестандартного runner добавить поддержку
   явных путей с прежними локальными значениями по умолчанию и проверкой версий.
   Создать Player/Saved до перенаправления вывода RunUAT, на чистом checkout
   каталога нет. Работать в отдельном временном каталоге задания, так как
   set_version.py пишет DefaultEngine.ini и public.json, а упаковщик очищает
   Build/AndroidApp и Saved/ApkCheck. Не коммитить результаты генерации.
4. Из корня вызвать `Player/Tools/package_android.sh Development` для первого
   обоснованного теста. По умолчанию скрипт выбирает Shipping. RunUAT BuildCookRun
   выполняет build/cook/pak/stage/package/archive для Android ASTC. Сохранить
   ES 3.1, Vulkan, параметры качества, встроенный OBB и bUseIoStore=False.
   Проверить на Development существующие шаблоны имени APK и пути к символам
   RefluxPlayer_Symbols_v1. Требовать единственный подходящий APK, непустой
   Build ID и полный список pak. Текущий код берёт первый APK и первый pak.
   При нескольких pak проверять все либо завершать задание ошибкой.
5. Сохранить обе проверки check_clean.py, включая извлечение
   assets/main.obb.png и содержимого pak через UnrealPak. Сохранить контроль
   компиляции материалов с единственным существующим исключением M_DG_Dof
   для GLSL_ES3_1_ANDROID. Проверить com.refluxplayer.app, SDK 29/36,
   единственный ABI arm64-v8a, три библиотеки и libUnreal.so внутри APK,
   валидную тестовую подпись. Документированный debug-ключ не подходит для
   обновления релизной установки. Производственные ключи в этот процесс не нужны.

Перенос всего задания на Linux потребует отдельной проверки UE Android host,
замены darwin-x86_64 в трёх скриптах, путей JDK/SDK и Binaries/Mac/UnrealPak,
macOS-специфичного cp -Rc и проверки NativeAOT. Для первой версии это лишний
объём работ. Обычный hosted Mac тоже потребует доставки лицензированного UE
и проверки лимитов диска и времени при каждом новом окружении.

### Порядок включения и контроль затрат

1. Реализовать автономный preflight без установки движка, restore, cook и
   выпуска APK. Проверять обязательные пути, версии, свободный диск, доступ
   на запись, синтаксис Bash/Zsh, настройки ABI, JSON/XML, чистоту, согласованность
   версии и наличие проверенного комплекта библиотек. Отдельно различать
   «нужны библиотеки» и «среда несовместима». Испытать отказ на отсутствующем
   Saved, неверном NDK и подменённой библиотеке с временными фикстурами.
2. Затем добавить отдельный android-arm64.yml только с workflow_dispatch,
   разрешить только защищённую main и доверенный код. Не направлять PR из
   форков на self-hosted runner. Изолировать задание и исключить доступ к
   личным данным Mac. Минимум contents: read, actions: read только при
   необходимости и наличии разрешения для поиска прогонов. Закрепить внешние
   actions по SHA. Для Git SHA-256 сначала проверить поддержку checkout.
   Запасной вариант — Git с поддержкой SHA-256, получение точного GITHUB_SHA
   и сравнение HEAD с ним до исполнения скриптов. Клонирование вершины ветки
   по имени из Windows workflow допускает гонку.
3. До выделения Mac проверить успешные и активные запуски по SHA, конфигурации,
   версии инструментов и наличию годного артефакта. При отсутствии API-доступа
   проверить через интерфейс. Задать concurrency для выделенного Mac, без
   отмены активной упаковки, и timeout по бюджету runner. Один Development
   на проверочный рубеж, без матрицы, расписания и автоматического Shipping.
4. Сначала искать доверенный комплект .so по точному ключу из содержимого
   Importer, native, tools/AotRoots, tools/AotPatch, обоих скриптов сборки
   библиотек, Directory.Build.props, версий SDK/ILLink, зависимостей, NDK,
   host, ABI, API и флагов. При промахе собрать один раз после preflight,
   проверить и сохранить с манифестом. Без частичного совпадения ключа.
   На доверенном Mac ограничить размер локальных DDC, Gradle и NuGet,
   разделить по версиям инструментов. Не кэшировать весь UE, дерево сборки,
   ключи или игровые данные.
5. Выгружать после всех проверок только Build/AndroidApp/RefluxPlayer-<версия>-android.apk
   и небольшой манифест с SHA-256, commit, версиями, Build ID и конфигурацией.
   Ограничить доступ и срок хранения, например 3 дня. Символы хранить приватно
   вне временного checkout, не выгружать Build целиком. При ошибке записать
   фазу и очищенную выборку причин. Повторять после исправления либо доказанного
   временного сбоя. В отчёте указать фактические ссылки на запуск и артефакт.
6. Приёмка CI — один проверенный APK с прослеживаемым происхождением и
   подтверждённый пропуск повторной сборки того же входа. Установка и замеры
   на Redmi 14C по E-049 остаются самостоятельным этапом.

**Проверка исследования.** Успешны bash -n для tools/build_android.sh и
native/build.sh, zsh -n для Player/Tools/package_android.sh и check_clean.py
(324 заглушки, 0 проблем). Изменены только docs/ANDROID_EGL_AUDIT.md и
docs/ROADMAP_ANDROID_EGL.md. Следующий шаг — подготовить и проверить автономный
preflight на доверенном Mac с UE 5.8 без запуска упаковки.

### E-050 — автономный preflight и бесплатный hosted runner

На чистом checkout упаковка может остановиться ещё при открытии журнала в
Player/Saved. Несовпадение NDK или подмена кэшированных библиотек может
обнаружиться гораздо позже. Для ранней проверки добавлены
`Player/Tools/android_preflight.py` и `Player/Tools/test_android_preflight.py`.
Из корня репозитория без загрузок и сборок:

```sh
python3 Player/Tools/android_preflight.py --repo-only
python3 Player/Tools/test_android_preflight.py
```

Первый режим требует Git с поддержкой SHA-256, Bash, Zsh и Python 3.9+.
Проверяет checkout, синтаксис трёх скриптов, check_clean.py, целевую платформу,
версию, AndroidRuntimeSettings и UPL. Для проверки Mac перед упаковкой
подготовить доступный для записи Player/Saved и выполнить:

```sh
python3 Player/Tools/android_preflight.py --min-free-gib "$DISK_BUDGET_GIB" --manifest "$TRUSTED_LIBS_JSON"
```

DISK_BUDGET_GIB — положительный целочисленный порог свободного места для
данного runner. Минимум для cook пока не измерен. TRUSTED_LIBS_JSON — путь
к независимому доверенному JSON-объекту с тремя парами «имя .so → SHA-256
в нижнем регистре» от поставщика проверенного комплекта. Не генерировать
эталон из проверяемого кэша. Проверяются заголовки ELF и хеши. Доверие к
манифесту и соответствие ключа кэша исходникам должен обеспечить будущий CI.
Проверка рассчитана на уже готовые библиотеки и текущие пути упаковщика.
Код 0 означает успех выбранных проверок, 1 — ошибка исходников, среды или
чтения входов, 2 при готовой среде — нет подтверждённого комплекта библиотек.
Перед пересборкой проверить причину, при несовпадении хеша изолировать кэш.
Проверка наличия инструментов не подтверждает лицензирование, совместимость
Xcode, работу Gradle, патч Electra, NativeAOT или успешность cook.

**Оценка GitHub-hosted.** [Репозиторий](https://api.github.com/repos/DeadFallen/reflux-player-64)
публичный. По [таблице GitHub](https://github.com/github/docs/blob/main/data/reusables/actions/supported-github-runners.md)
стандартные runner для публичных репозиториев бесплатны. Для `macos-26`
заявлены 3 ядра M1, 7 ГБ RAM и 14 ГБ SSD. Это спецификация, фактическое
свободное место нужно измерить в задании. По [манифесту образа ARM64](https://github.com/actions/runner-images/blob/main/images/macos/macos-26-arm64-Readme.md)
версии 20261215.0569.1 доступны JDK 21, .NET 10, Android SDK 36 и Build Tools.
NDK по умолчанию 27.3.13750724, требуемый 27.2.12479018 и UE 5.8 не указаны.
JAVA_HOME_21_arm64 сам по себе не удовлетворяет поиску JDK упаковщиком.

Бесплатный Mac подходит для проверки исходников. Нативный этап возможен
после подготовки точного NDK и совместимого ILLink. Для полного APK на
стандартном образе сейчас нет подтверждённого способа доставить лицензированную
UE с Android, разместить её вместе с cook/DDC и выполнить упаковку в пределах
ресурсов. Не размещать UE в публичных артефактах. Сохранить вариант с готовым
доверенным Mac для APK. Платные runner не нужны для следующей проверки.

На Linux от базы b4ade9f прошли repo-only (324 заглушки, 0 проблем) и три
теста preflight на фикстурах, включая отсутствие Saved, неверный NDK,
порог диска, ABI, подмену .so и коды возврата. Полная проверка вернула 1
из-за отсутствия macOS, UE, SDK/NDK и JDK по ожидаемым путям. Actions и
APK не запускались. Следующий шаг — ручной workflow_dispatch только для
repo-only и инвентаризации свободного места и путей на бесплатном macos-26.

### E-050 — ручная диагностика macos-26

Манифест образа не показывает доступное место после checkout и реальные пути
инструментов. В [711dc83](https://github.com/DeadFallen/reflux-player-64/commit/711dc83bc3cae1087d3d1c9089f8da5aef36f749017e1d5faca5b8a81774e2a5)
добавлен [android-preflight.yml](../.github/workflows/android-preflight.yml).
В Actions выбрать Android ARM64 preflight (macos-26) → Run workflow → main.
Только workflow_dispatch, публичный репозиторий, стандартный macos-26,
permissions пусты, лимит выполнения 5 минут. Установок, компиляции и
выгрузки артефактов нет.

В Summary проверять версию образа, архитектуру, hw.memsize в байтах, df до
checkout, свободные GiB после checkout, версии инструментов и список
препятствий для упаковки. В логах тестов значения свободного места относятся
к временным фикстурам. Ошибка получения точного SHA-256, проверки исходников
или тестов прерывает job. Отсутствие UE, NDK или готовых .so отражается
в Summary отдельно и само по себе не означает сбой диагностики.

Локально проверены YAML, синтаксис Bash, выполнение блока диагностики на
Linux, repo-only (324 заглушки, 0 проблем) и 3 теста preflight.
GitHub зарегистрировал workflow и принял
[запуск 52948033206](https://github.com/DeadFallen/reflux-player-64/actions/runs/52948033206)
для 711dc83. Перед запуском других прогонов на этом SHA не было.

Спустя 11 минут статус queued, runner не назначен, шаги не начинались.
Это ожидание инфраструктуры до старта job. Повторный запуск не нужен.
Следующий шаг — сверить Summary этого же запуска с требованиями E-050
и зафиксировать реальные показатели после назначения runner.

### E-050 — бесплатный Ubuntu 24.04 для APK ARM64 ASTC

**Итог.** Бесплатная диагностика подтверждена. Полная упаковка Reflux Player
пока заблокирована отсутствием проверенного бинарного UE 5.8 для Linux с
Android и неизвестным пиковым расходом диска. Предыдущий [macOS run](https://github.com/DeadFallen/reflux-player-64/actions/runs/52948033206)
завершился без назначения машины из-за дефицита hosted runner. Это не ошибка
скриптов проекта.

**1. Контейнер Epic.** Кандидат — `ghcr.io/epicgames/unreal-engine:dev-slim-5.8`.
Для [манифеста](https://ghcr.io/v2/epicgames/unreal-engine/manifests/dev-slim-5.8)
получен HTTP 401. API списка версий требует read:packages, доступ к
EpicGames/UnrealEngine через текущую привязку вернул 404. Страницы Epic
блокировались сетевой политикой облака. Существование именно этого тега,
digest, размер и содержимое не подтверждены. Нужен уже разрешённый доступ
лицензированного пользователя к Epic и GHCR. Права не расширялись.
При наличии доступа сначала запросить только manifest для linux/amd64 и
конфигурацию, проверить точный тег и digest. Сумма размеров сжатых слоёв
не даёт размера после распаковки. См. [Epic Containers Quick Start](https://dev.epicgames.com/documentation/en-us/unreal-engine/containers-quick-start-for-unreal-engine).

**2. Android target.** Linux/amd64 указывает архитектуру хоста. Суффикс slim
не гарантирует Android. Для сравнения, [сторонний шаблон ue4-docker](https://github.com/adamrehn/ue4-docker/blob/7f1eccc538b39097f1f196609642cf640d87226e/src/ue4docker/dockerfiles/ue4-minimal/linux/Dockerfile#L33-L37)
выбирает HostPlatformOnly=true. Это не доказательство состава образа Epic.
До загрузки запросить у поставщика список компонентов/параметры BuildGraph.
В уже установленной копии проверить InstalledPlatformInfo, модули
AndroidTargetPlatform и Android_ASTC для Linux Editor, Android ARM64
библиотеки и receipts для выбранной конфигурации, UBT/UAT, Linux UnrealPak,
ShaderCompileWorker, поддержку GLES/Vulkan и Electra. Отдельно проверить
SDK через Turnkey VerifySdk без UpdateIfNeeded. Установка NDK не добавляет
отсутствующие модули движка. Окончательная проверка — cook и упаковка
приложения отдельным разрешённым запуском.

**3. Минимальный Installed Build.** Искать готовую лицензированную сборку
Linux x86_64 с Android у Epic или доверенного поставщика внутри команды.
Проверенного бесплатного источника такого бинарного набора пока нет.
Ориентиры для проверки уже готового набора по [Installed Build Reference](https://dev.epicgames.com/documentation/en-us/unreal-engine/installed-build-reference-guide-for-unreal-engine)
— WithAndroid=true, HostPlatformOnly=false, поддержка Linux host, без
посторонних целей и заранее созданного DDC. Сверить параметры с XML
конкретной версии. Исключение DDC увеличит расход при первом cook.
BuildGraph сам не является каналом скачивания готовой сборки. Изготовление
из исходников исключено. Не публиковать UE и его слои в открытых артефактах
или кэшах. Стоимость и условия приватной доставки также требуют проверки.

**4. Реальный запуск.** [Workflow](../.github/workflows/ubuntu-android-probe.yml)
в [7b78598](https://github.com/DeadFallen/reflux-player-64/commit/7b7859897256af2b34fb333a78c721a7a38b08d7a1a818fee651131db9328b22)
прошёл локальную проверку YAML и bash -n. Один [запуск 52956660008](https://github.com/DeadFallen/reflux-player-64/actions/runs/52956660008)
на стандартном бесплатном ubuntu-24.04 публичного репозитория успешен.
[Задание measure](https://github.com/DeadFallen/reflux-player-64/actions/runs/52956660008/job/163959254179)
выполнялось 11:30:20–11:30:30 UTC 31.12.2026. Сработали замеры, затем
получение и сверка SHA-256 без исполнения кода проекта. До checkout на
одноразовом hosted runner удалялись только найденные обычные каталоги
GHCup, Swift, PowerShell, CodeQL и Chromium по фиксированным путям, без
удаления SDK, Docker и .NET. Установка UE и компиляция не запускались.

Счётчики [запуска №52956660008](https://github.com/DeadFallen/reflux-player-64/actions/runs/52956660008)
переданы пользователем после независимой проверки журнала. Пересчёт по 2³⁰
байт на ГиБ и разность до и после очистки проверены локально.

| Счётчик | Байт | ГиБ |
|---|---:|---:|
| before_bytes | 91104145408 | 84,85 |
| after_bytes | 98411638784 | 91,65 |
| reclaimed_bytes | 7307493376 | 6,81 |
| post_checkout_bytes | 98396491776 | 91,64 |

После checkout свободное место уменьшилось на 15 147 008 байт.
Для расчёта взять post_checkout_bytes / 2^30
и сравнить с одновременным пиком хранения UE (включая временные слои),
недостающего SDK/NDK, Gradle, DDC, Intermediate, staging, APK, символов
и распакованного ApkCheck плюс запас. Не складывать свободное место
разных путей одного тома. При запуске контейнера через jobs.container
pull предшествует шагам очистки. Будущий вариант должен сначала освободить
место на хосте и проверить бюджет, затем получать разрешённый образ.

**5. Перенос.** [Манифест Ubuntu](https://github.com/actions/runner-images/blob/ab6736e9343b4ca60ed9b56f1b08e19b70508e2b/images/ubuntu/Ubuntu2404-Readme.md)
указывает JDK 21, API 36 и NDK 27.3 по умолчанию, без 27.2.12479018.
Это ориентир, не замер конкретной машины. В tools/build_android.sh и
native/build.sh выбирать linux-x86_64 вместо darwin-x86_64 на Linux,
явно задавать ANDROID_NDK_HOME, сохранить clang API 29 и linux-bionic-arm64.
В Player/Tools/package_android.sh поддержать ANDROID_HOME, JAVA_HOME,
NDKROOT и UE, создать Saved, использовать Binaries/Linux/UnrealPak и
linux-x86_64/bin/llvm-readelf, заменить cp -Rc на cp -a, оставить Zsh
с проверкой наличия либо переписать glob (N) на Bash nullglob.
Проверить регистр путей, наличие Linux Editor target и работу UPL,
символов, debug-подписи, всех pak и check_clean.py. Сохранить параметры
BuildCookRun Android ASTC. Player/Tools/android_preflight.py сейчас намеренно
проверяет Mac, понадобится отдельная ветка проверок Linux. Изменений
игрового кода, сборочных скриптов и графических настроек нет.

**6. Нативные зависимости.** Можно отделить от UE в Ubuntu job. Для начала
кэшировать целиком три .so из tools/build_android.sh. Для независимого
переиспользования разделить вызов native/build.sh (ASTC и видео) и
dotnet publish (импортёр). Первый ключ зависит от native/, NDK, ABI,
API и флагов, второй дополнительно учитывает Importer, AotPatch, AotRoots,
Directory.Build.props, SDK, ILLink и граф NuGet. Проверить несовпадение
Mono.Cecil 10.0.14 с выбранным SDK до NativeAOT. Использовать точное
совпадение ключей доверенной main, ограничить объём бесплатной квотой,
проверять ELF64/AArch64, выравнивание сегментов, экспорты и независимый
SHA-256 перед копированием в Player/Build/RefluxLibs. В кэш не включать UE,
ключи или игровые данные. Выполнимость NativeAOT на Linux не проверялась.

### E-050 — готовый Linux ZIP UE 5.8 вместо Docker

**Решение.** ZIP остаётся кандидатом. Поддержка Android ARM64 ASTC, пиковый
расход места и разрешённая автоматическая доставка в Actions пока не доказаны.
Сборки и повторная диагностика не запускались. Изменены только этот аудит и
docs/ROADMAP_ANDROID_EGL.md.

**Доступность.** Ссылки для проверки у Epic — [Linux](https://www.unrealengine.com/linux),
[Linux Quickstart](https://dev.epicgames.com/documentation/en-us/unreal-engine/linux-development-quickstart-for-unreal-engine?application_version=5.8)
и [EULA](https://www.unrealengine.com/en-US/eula/unreal). Сеть Cloud вернула
403 на CONNECT к www.unrealengine.com и dev.epicgames.com до получения страниц.
Это ограничение проверки, а не отказ Epic в лицензии. Независимые рецепты AUR
для [5.8.0](https://github.com/archlinux/aur/blob/549227ba3b0dc01b630af4b4f973da9dc4cdaa67/PKGBUILD)
и [5.8.2](https://github.com/archlinux/aur/blob/092bd1cb17abb38fd77f423bd0f27224ccc58534/PKGBUILD)
указывают ручную загрузку Linux_Unreal_Engine_5.8.0.zip и
Linux_Unreal_Engine_5.8.2.zip с портала Epic для Linux x86_64.
Это исторические сведения. Доступность конкретного патча сейчас не проверена.
Опциональный android-ndk в рецепте не подтверждает наличие SDK движка для Android.

**Размеры.** Для точного патча нет локального ZIP, официального Content-Length
или списка файлов. Размер архива и фактический размер установки неизвестны.
[Сторонняя оценка](https://github.com/Babon-Innovations-b-v/score/issues/216#issuecomment-7133017643)
около 63 GB после распаковки не содержит измерения для конкретного ZIP.
При условных 63 десятичных GB (58,67 ГиБ) из 91,64 ГиБ останется 32,97 ГиБ
на ZIP и временные файлы распаковки. Если подразумевались 63 ГиБ, останется
28,64 ГиБ. Это сценарии, не гарантия вместимости. Для последовательных стадий
после checkout с удалением ZIP до cook требуется:

- при извлечении — ZIP + распакованные файлы на диске + временные файлы + запас;
- затем — распакованный UE + дополнительные инструменты и библиотеки + пиковые
  DDC, Gradle, Intermediate, staging, символы, APK и ApkCheck + запас.

Каждый пик должен отдельно помещаться в доступное место. Сравнить с текущим
свободным местом перед работой, поскольку 91,64 ГиБ относятся к одной машине.

**Как проверить конкретный ZIP.** Владелец лицензированной копии может получить
агрегаты на машине с архивом без его передачи, распаковки или запуска движка.
Путь передать как ZIP в окружении. Скрипт читает центральный каталог ZIP64.

```sh
python3 - "$ZIP" <<'PY'
import os, sys, zipfile
path = sys.argv[1]
with zipfile.ZipFile(path) as z:
    files = [f for f in z.infolist() if not f.is_dir()]
    print("archive_bytes", os.stat(path).st_size)
    print("uncompressed_bytes", sum(f.file_size for f in files))
    names = ["/" + f.filename.lower() for f in files]
    for token in ("/engine/binaries/linux/unrealeditor-android",
                  "/engine/binaries/linux/unrealpak", "/engine/binaries/android/",
                  "/intermediate/build/android/", "/arm64/", "android_astc",
                  "/engine/config/baseengine.ini", "/engine/build/build.version"):
        print(token, sum(token in name for name in names))
PY
```

Сумма размеров записей — логический объём, фактическое выделение места
измеряется отдельно после извлечения на целевую ФС. Совпадения имён дают
только ориентир. ASTC может быть частью общего модуля Android, а arm64
может относиться к другой платформе. Сверить Build.version, InstalledPlatformInfo,
Linux-модули AndroidTargetPlatform, поддержку формата Android_ASTC, целевые
библиотеки и receipts Android arm64 для Development, инструменты cook и UAT
по перечню выше. Linux Editor сам по себе этих возможностей не доказывает.

**Автоматизация.** Подтверждён только описанный сторонними упаковщиками ручной
путь. Поддерживаемый Epic неинтерактивный способ получить именно этот ZIP
в GitHub Actions с учётной записью лицензиата не установлен. Не закладывать
постоянную публичную ссылку, cookies пользователя или публикацию ZIP в GitHub.
При наличии официального канала CI предварительно проверить право на обработку
на hosted runner, срок действия доступа, целостность и отсутствие секретов в
логах. Частное хранение уже полученного архива допустимо рассматривать только
после проверки условий Epic, ограничения круга лиц и нулевой стоимости хранения
и передачи. Разрешение на такой способ в этом исследовании не установлено.

### E-050 — проверка каталога ZIP64 Linux UE 5.8.4

[Единственный запуск 52960647234](https://github.com/DeadFallen/reflux-player-64/actions/runs/52960647234)
на [f3fbb3d](https://github.com/DeadFallen/reflux-player-64/commit/f3fbb3d0b32d1ee48b4fc2e7ad8ddf4a9782cee37b6524bdf2996c15e0882a2a)
успешен. Источник и версия указаны владельцем ссылки. Измерения ниже
заменяют прежнюю оценку 63 GB. Содержимое Build.version, подпись, CRC и
исполняемость не проверялись.

**Метод.** .github/workflows/ue-zip-probe.yml ограничен ручным запуском
на main исходного публичного репозитория, без прав GITHUB_TOKEN. До шага
с секретом сверяется SHA ветки. tools/ue_zip_probe.py получает URL только
через окружение этого шага, требует HTTPS и HTTP 206 с точным Content-Range,
не следует редиректам, не печатает URL, строки сервера, имена файлов или
тексты исключений. Список прочитан в памяти через zipfile, без открытия
элементов и публикации каталога. Все запросы Range прошли. Суммарный объём
тел ответов 47 217 752 байта (45,03 МиБ при лимите 100 МиБ).
Локально проверены YAML, синтаксис Bash и 3 теста tools/test_ue_zip_probe.py
на фикстурах ZIP64, лимита, неподходящих ответов и скрытия исключений.
Полной загрузки, распаковки и компиляции не было.

**Расчёт диска** по [аннотациям задания](https://github.com/DeadFallen/reflux-player-64/actions/runs/52960647234/job/163972435241)
и свободному месту после checkout из запуска 52956660008. Диагностика ZIP
не повторяла очистку диска. Обработано 299 959 файлов без каталогов.

| Показатель | Байт | ГиБ |
|---|---:|---:|
| Архив по Content-Range | 39 819 212 076 | 37,08 |
| Сумма распакованных размеров | 76 967 950 798 | 71,68 |
| Оценка с округлением каждого файла до 4 КиБ | 77 674 815 488 | 72,34 |
| ZIP и распакованные файлы одновременно | 117 494 027 564 | 109,42 |
| Бюджет Ubuntu после checkout | 98 396 491 776 | 91,64 |
| Дефицит при обычной распаковке | 19 097 535 788 | 17,79 |
| Остаток без локальной копии ZIP | 20 721 676 288 | 19,30 |

Разности рассчитаны до округления. Даже без округления файлов пик составит
108,77 ГиБ. Обычная загрузка ZIP на тот же том с последующим удалением
после извлечения не помещается. При извлечении без хранения полного ZIP
останется ориентировочно 19,30 ГиБ до учёта каталогов, временных файлов,
NDK, Gradle, DDC, Intermediate, staging и ApkCheck. Это верхняя оценка
бюджета следующих стадий при принятой модели блоков, не измерение пика cook.

**Состав по именам.** Группы пересекаются. Проверка не устанавливала версии
и зависимости каждого бинарника.

| Компонент | Совпадения |
|---|---|
| Linux UnrealEditor, UnrealPak, ShaderCompileWorker | по 1 |
| RunUAT.sh, AutomationTool.dll, UnrealBuildTool.dll | 1, 1, 6 |
| Binaries/Android, в том числе .target | 9, из них 3 |
| Android с arm64 или aarch64 в пути | 96 |
| Библиотеки .a/.so в Android, из них с ARM64 в пути | 138, из них 46 |
| Intermediate/Build/Android | 1 892 .precompiled и 5 904 .a/.o |
| Linux .so с Android в имени | 10, из них 0 с точной подстрокой AndroidTargetPlatform |
| ASTC, Android_ASTC или AndroidASTC, Linux ASTC, TextureFormatASTC .so | 99, 1, 20, 4 соответственно |
| Пути Electra с Android | 138 |
| Три проектные библиотеки Reflux | 0, нужны отдельно из tools/build_android.sh |

**Вывод.** Доступ по предоставленной ссылке на момент запуска подтверждён для
Range. Срок действия, постоянный канал получения новых ссылок и разрешение
на полную доставку в CI этим не установлены. Есть прямые признаки Android
ARM64 и ASTC, но нулевое совпадение AndroidTargetPlatform может отражать
другое имя или компоновку модуля. Работоспособность цели не подтверждена.
Следующий шаг — сверить InstalledPlatformInfo, список Linux-модулей и
Android receipts с доступной лицензированной копией до принятия решения
о потоковом извлечении. Повторный запуск и сборка не запланированы.

### E-050 — локальный dry-run профиля Linux → Android ARM64 ASTC

По одному имени `AndroidTargetPlatform` нельзя определить состав установленной
платформы. В `tools/ue_zip_probe.py --dry-run` сохранена инвентаризация по именам
и добавлено чтение выбранных описаний. Проверка сверяет `Build.version`,
признак `InstalledBuild.txt`, записи Android в конфигурации платформ,
`UnrealEditor.modules` и относящиеся к Android/ASTC Linux-манифесты с файлами,
на которые они ссылаются. Для Android receipts категории Development и ARM64
учитываются отдельно и совместно. Ссылки на build products, runtime dependencies
и выборочные Core `.precompiled` проверяются по регистрозависимому каталогу.
Это проверка структуры. Состояние инструментов, сборка и совместимость
установленной платформы остаются открытыми.

Профиль исключает только отдельные деревья `Templates`, `FeaturePacks` и
`Samples` верхнего уровня при однозначном определении корня UE по
`Engine/Build/Build.version`. Эти деревья предназначены для создания или
импорта проектов. Reflux Player собирается из существующего `.uproject`.
При неопределённом корне сохраняется всё. Профиль сохраняет Engine Content,
плагины, метаданные, библиотеки, символы и файлы других платформ. Каталоги с
конфликтами путей отклоняются. Содержимое ссылок в этом режиме не читается.
Счётчики показывают логический размер сохраняемых и исключаемых файлов,
оценки с округлением до 4 КиБ, разбивку исключений и поправку на каталоги.
Остаток считается от исторических 91,64 ГиБ Ubuntu до SDK, DDC и упаковки.
Оценка не учитывает точную раскладку блоков или пики записи.

Лимит тел HTTPS Range остался 100 МиБ. Для описаний действует максимум 64
чтения и 2 МиБ на запись. Если оставшийся бюджет не покрывает локальный
заголовок и данные, запись пропускается со счётчиком. Ответы без HTTP 206,
включая редиректы, и несогласованные диапазоны прерывают проверку. Секрет
поступает только в шаг ручного workflow на доверенной `main`. Отчёт содержит
фиксированные поля и числа. Извлечение файлов отсутствует в интерфейсе
dry-run.

Проверено локально 9 тестами `python3 -B tools/test_ue_zip_probe.py`.
Обычный ZIP и ZIP64 проверены через имитацию HTTPS Range, в том числе с
обёрткой каталога. Тесты сверяют счётчики, ссылки из манифестов и receipts,
сохранение спорных файлов, отказ при некорректных путях и ответах сервера,
неполное тело, изменение ETag, бюджет и отсутствие деталей исключений в
выводе. YAML и синтаксис Bash ручного workflow также проверены локально.
Новый запуск GitHub Actions в рамках этой проверки не выполнялся. Черновик
извлечения из прерванного сеанса сохранён в локальной ветке
`e050-interrupted-draft` и требует отдельной проверки.

Следующая проверка E-050 — dry-run этого профиля на реальном архиве, когда ограничения
сеанса допускают запуск CI. Полученные сохранённые и исключённые размеры и
разрешённые ссылки из receipts позволят уточнить достаточность диска и
выбрать следующий тест инструментов.

### E-050 — сохранение зависимостей в профиле извлечения

В исходном dry-run совпадение ссылки с каталогом ZIP могло засчитываться
даже для файла, исключаемого профилем. Теперь анализатор сначала разрешает
ссылки из конфигураций платформ, Linux `.modules`, Android receipts и Core
`.precompiled`. Разрешённые пути остаются в профиле, в том числе внутри
обычно исключаемых деревьев. Отчёт отдельно считает ссылки, найденные в ZIP,
и ссылки, цели которых сохранены. Счётчики `rescued_files` и `rescued_bytes`
показывают уникальные файлы и байты, оставленные по этому правилу. Анализ
охватывает прочитанные описания в пределах 100 МиБ. Ссылки вне доступного
набора описаний и состав самих бинарников остаются непроверенными.

Изменены `tools/ue_zip_probe.py` и `tools/test_ue_zip_probe.py`. Прошли
10 локальных тестов. Регрессия покрывает три варианта в `FeaturePacks`:
подтверждённая зависимость сохраняется, отсутствующая ссылка учитывается
отдельно, файл без ссылки исключается. Локальная ветка
`e050-interrupted-draft` проверена, её вершина `8e59f4c`.

Единственный ручной [запуск №52994844612](https://github.com/DeadFallen/reflux-player-64/actions/runs/52994844612)
на доверенной `main` проверил SHA коммита `1b6f514` и остановился на HTTP 403
при первом запросе Range. Анализатор не читал тело ответа. Причина отказа
на стороне источника не установлена. Состав Android-модулей и receipts,
сохраняемый объём и остаток для нового профиля не измерены. Предыдущий
[каталог №52960647234](https://github.com/DeadFallen/reflux-player-64/actions/runs/52960647234)
даёт 71,68 ГиБ логических данных всего архива, 72,34 ГиБ в модели блоков и
ориентир 19,30 ГиБ остатка для всего движка без локального ZIP, до учёта
каталогов и упаковки. Это исторические показатели полного каталога.

Следующий шаг E-050 доступен после восстановления HTTP 206 для
`UE_DOWNLOAD_URL`. Снять счётчики реального профиля одним dry-run.


### E-050 — возобновляемая выдача ссылки UE 5.8.4 (исследование 2026-12-31)

**Статус:** проект решения, не готовая авторизация. Проверена текущая `main`
на `301c0fbd050231cec630127ead95695031916dccbdac1c920c7add85107edec1`,
`tools/ue_zip_probe.py` (Remote.fetch) и `.github/workflows/ue-zip-probe.yml`.
Последний dry-run остановился на HTTP 403; истечение ссылки сообщено
владельцем, но причину конкретного ответа 403 CI не определил.
Нет разрешённого и подтверждённого сквозным тестом канала автоматической
выдачи Linux ZIP. Новый сетевой/CI тест, компиляция и скачивание не запускались.

**Доказательства по источникам:**

- [Epic Linux downloads](https://www.unrealengine.com/en-US/linux) — официальный
  пользовательский канал. [Карта API EAM](https://github.com/AchetaGames/Epic-Asset-Manager/blob/main/docs/api-map.md)
  описывает подписанные S3 URL с часовым сроком и отдельную cookie-сессию
  Cosmos для этой страницы. Срок конкретной ссылки определять по параметрам
  подписи, не считать час гарантированным.
- [EAM epic_download.rs](https://github.com/AchetaGames/Epic-Asset-Manager/blob/a329955c52923777be832891b42d31a061a65c49/src/ui/widgets/logged_in/engines/epic_download.rs)
  вызывает try_engine_versions("linux"), при ошибке заново устанавливает
  Cosmos-сессию через exchange code и повторяет запрос. Это не официальный
  инструмент Epic и не реализация бессрочного CI-доступа.
- [egs-api 0.14.0](https://docs.rs/crate/egs-api/0.14.0), [cosmos.rs](https://github.com/AchetaGames/egs-api-rs/blob/master/src/api/cosmos.rs),
  [examples/common.rs](https://github.com/AchetaGames/egs-api-rs/blob/master/examples/common.rs)
  и [examples/cosmos.rs](https://github.com/AchetaGames/egs-api-rs/blob/master/examples/cosmos.rs):
  библиотека MIT умеет освежать OAuth-сессию и создавать Cosmos-сессию,
  но engine_versions запрашивает /api/blobs/linux. Пример сохраняет UserData
  после обновления и при неудаче требует интерактивный вход. Пример не
  использовать в CI как есть: токены на диске, вывод личных данных и ошибок.
- [PR #60](https://github.com/AchetaGames/egs-api-rs/pull/60) от 31.03.2026
  открыт, не слит. Описано прекращение старого доступа к blobs API; предложен
  fallback на данные blobs в HTML/Next.js страницы Linux и новая структура
  downloadUrl. Это экспериментальный источник, не гарантия доступа к 5.8.4.
  Diff пишет части cookies и сырого ответа в debug; не тянуть PR в CI без
  ревью/удаления утечек. Не копировать launcher credentials, private API keys,
  не обходить CAPTCHA, MFA, антибот-проверки, EULA или ограничения доступа.
- [Epic Auth Web APIs](https://dev.epicgames.com/docs/web-api-ref/authentication)
  подтверждает OAuth access/refresh tokens для зарегистрированного клиента
  и их срок. Не обещает право EOS-клиента на Cosmos или Linux Installed Build.
  Собственный EOS client_credentials даёт авторизацию приложения, не
  право скачивать ZIP пользователя. Уточнить у Epic поддержку автоматизированного
  скачивания лицензиатом с GitHub-hosted CI, область полномочий OAuth клиента,
  правила хранения session state и допустимость получения новой ссылки
  при возобновлении. Не считать MIT библиотеки лицензией на UE.
- [AWS S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html):
  срок проверяется при начале каждого HTTP-запроса; длительный уже открытый
  ответ может продолжаться, но новый Range после истечения не пройдёт.
  Изменение X-Amz-Expires нарушит подпись. [GitHub cache](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching):
  fork PR может читать base caches, поэтому UE ZIP/дерево и секреты туда
  не помещать.

**Предлагаемая архитектура (после подтверждения допустимого канала).**
Сохранить текущий ручной UE_DOWNLOAD_URL как временный, ограниченный
диагностический режим. Не запускать повторные full build с просроченным URL.
Внести один узкий diff: provider `tools/ue_url_provider.py` (или маленький
закреплённый Rust helper, если выбран поддерживаемый Epic OAuth-клиент)
и адаптер в Remote в `tools/ue_zip_probe.py`. Provider выдаёт объект
{url, expires_at, filename, size} в памяти, не в stdout/артефакт/GITHUB_OUTPUT.
Указать точный Linux_Unreal_Engine_5.8.4.zip, не latest и не похожий ZIP
Fab/Bridge. Проверить TLS, строгий allowlist подтверждённых Epic/S3 hosts,
никаких общих доменов S3 или произвольных редиректов. Извлечение URL только
из авторизованного разрешённого источника. Невозможность получить точную
версию — терминальная ошибка. Успешный вход не считается доказательством
доступа к ZIP.

Remote сохраняет прежние строгие 206 и Content-Range, размер, identity
encoding, длину и бюджет; фиксирует исходный host/path (без query), strong
ETag и size при первом запросе. До каждого нового Range проверяет TTL
(резерв 5 минут как стартовая настройка); при истечении или 401/403
один раз вызывает provider и повторяет тот же диапазон после проверки
идентичности объекта: тот же стабильный ключ (или проверенная version ID),
тот же размер и strong ETag. При отсутствии надёжного идентификатора,
изменении объекта, 412, 200, несовпадении границ — stop, не склеивать версии.
Не повторять 403 по кругу; отказ авторизации и EULA требуют ручного вмешательства.
Для временного сетевого сбоя/429/5xx — ограниченный retry с задержкой и
Retry-After; при обрыве повтор с последнего подтверждённого блока,
не продвигать offset после частичного ответа. Общий сетевой бюджет
100 МиБ dry-run должен считать и повторно принятые байты. Сохранить
проверки профиля/receipts и зависимостей.

Для последующего streaming extraction нужен отдельный режим с лимитом диска,
операционным буфером/кэшем диапазонов (например, 8–32 МиБ, подобрать по тесту),
чтобы не делать запрос на каждый мелкий read. Писать выбранные файлы во
временный путь и атомарно завершать после проверки размера/CRC; при повторе
диапазона не подавать байты в декомпрессор дважды. При невозможности сохранить
состояние декомпрессора перезапускать только текущий файл. Не извлекать
небезопасные пути, symlink escape или неподтверждённые ссылки. CRC выявляет
ошибки передачи, не заменяет доверенный checksum/версию и TLS. Не выбрасывать
подтверждённые dependencies и не расширять исключения без доказательств.

**Lifecycle секретов.** Вариант автоматизации только с полномочиями,
подтверждёнными Epic: первоначальный интерактивный вход владельца с MFA и
принятием им нужной EULA, token/refresh state в защищённом постоянном
хранилище, обновление до истечения, пересоздание Cosmos при необходимости.
Отдельно проверить ротацию refresh token: если новый токен аннулирует старый,
обычный static Actions secret не переживёт следующий эфемерный runner.
Сериализация в кэш, артефакт, лог, git или job output недопустима. GITHUB_TOKEN
с permissions:{} не обновляет Actions secrets; не выдавать ему или PAT
новые административные права ради этого. Если ротация не поддерживает
безопасное бесплатное сохранение — остановиться, выбрать интерактивную
повторную авторизацию либо уже имеющийся контролируемый runner/private
secret store, не обещать бессрочность. Новые права, сервисы и платные
ресурсы — отдельное согласование. Использовать узкие credentials, ограниченный
scope и защиту environment/ветки, только workflow_dispatch на исходной
доверенной main с проверкой SHA, никакие fork PR/pull_request_target/чужие
скрипты. Не печатать производные URL, cookie, заголовок Authorization,
OAuth response, тела ошибок, stacktrace с URL; маскировать производные
значения, не полагаться только на redaction GitHub. Не передавать Epic
секреты компилятору, UAT или сторонним Actions. Удалять временные credentials
после шага; нормальная ошибка — фиксированный код без чувствительных данных.

**Лицензия/стоимость.** [Epic о новой EULA 5.9](https://www.unrealengine.com/news/whats-changing-in-the-unreal-engine-eula-with-5-9)
и [анонс 5.9](https://forums.unrealengine.com/t/unreal-engine-5-9-released/2880274)
уточняют, что прежние версии могут оставаться под ранее принятой EULA.
Не переносить автоматически разрешения на публичное распространение
source 5.9 на binary ZIP 5.8.4. Проверить фактически применимую EULA
[у Epic](https://www.unrealengine.com/en-US/eula/unreal) и условия автоматизации;
не принимать новую EULA скриптом. В публичном репозитории и Releases
не размещать ZIP, editor, SDK/Engine Tools, токены или игровые файлы.
Стандартный публичный GitHub-hosted runner бесплатен, но безопасный
постоянный secret store, разрешённая автоматизация и полный APK в пределах
диска пока не доказаны. Контролируемый self-hosted runner с ранее загруженным
лицензированным UE устраняет зависимость от URL, если такая машина уже
есть; в публичном проекте не давать ему обслуживать недоверенные задания.
Альтернативный официальный GitHub source route не равен готовому ZIP
и потребует отдельного расчёта ресурсов сборки UE; сейчас не использовать.

**Следующий дешёвый gate:** после подтверждения допустимого способа выдачи
и хранения credential — статические тесты provider/Remote с mock clock,
двумя фиктивными ссылками на один ZIP64, ротацией, ошибкой 403 и обрывом,
проверки mismatch ETag/size/key, запретов редиректа, превышения бюджета
и отсутствия секретов в логах. Затем один ручной auth-only preflight
на доверенной main: получить две свежие ссылки без вывода; Range 0–0
с обеих, повтор небольшого диапазона, проверить совпадение идентичности,
обновить сессию принудительно и проверить её повторно между заданиями
без разглашения токенов. Протухание моделировать локально, не ждать час
на runner. Только после этого один реальный dry-run с лимитом 100 МиБ,
подтвердить Build.version, InstalledBuild.txt, Android ARM64/ASTC receipts,
фактический профиль и остаток диска. Не запускать APK, UAT, SDK install
или полную распаковку. Статусы получения URL и реального dry-run остаются [ ].

Изменения исследования — только документация; ни одна задача сборки или
device verification не закрывается. При отсутствии допустимого канала
не повторять попытки авторизации, оставить E-050 заблокированным и
использовать ручной URL только для целевой дешёвой проверки.

### E-050 — проверка допуска автоматической авторизации

**Блокер.** Для точного Linux Installed Build UE 5.8.4 нет подтверждённого
канала, который разрешает лицензиату получать свежую ссылку из публичного
GitHub Actions с помощью собственного OAuth-клиента. Требуется подтверждение
Epic для пары «тип клиента и полномочия → выдача Linux ZIP 5.8.4». Ранее
успешный HTTP Range проверял готовую ссылку. Последующий HTTP 403 не
определяет, было ли причиной истечение подписи или иной отказ доступа.

| Механизм | Что проверено | Что остаётся подтвердить |
|---|---|---|
| Device authorization (`device_code`) | Это способ интерактивно авторизовать клиент на другом устройстве. Документация или демонстрация входа в Store сама по себе не подтверждает доступ к Linux ZIP. | Epic должен подтвердить поддержку grant для собственного клиента лицензиата и выдачу этого дистрибутива его токену. |
| OAuth refresh token | Описанный Epic refresh продлевает сессию клиента в пределах предоставленных полномочий. В сторонней реализации обновление OAuth и создание веб-сессии Cosmos разнесены. | Не установлено, что обновлённый токен авторизует выдачу Linux ZIP и есть поддерживаемый endpoint для точной версии. |
| Сторонний Cosmos и fallback со страницы Linux | Проверены OAuth- и Cosmos-части исходников и статус PR #60. PR открыт и не слит. | Публичного подтверждения контракта, стабильности и допуска к использованию в hosted CI нет. |

Прямые запросы публичных страниц Epic о загрузке Linux, Linux Quickstart,
Auth Interface и Web API не прошли прокси среды. Получен CONNECT 403 как
в обычном, так и в расширенном режиме. Это ограничение доступа к
документации из среды. Оно не подтверждает запрета со стороны Epic. Данные
стороннего клиента использованы как сведения об устройстве сессий, без
запросов к протоколам авторизации и без передачи credentials.

Проверенные материалы включают [официальный канал загрузки Linux](https://www.unrealengine.com/en-US/linux),
[Epic Auth Web API](https://dev.epicgames.com/docs/web-api-ref/authentication),
[egs-api-rs на fc78686](https://github.com/AchetaGames/egs-api-rs/tree/fc78686ceb50e305a788ffc3fdc3c8f05660a1b5/src/facade),
[PR #60](https://github.com/AchetaGames/egs-api-rs/pull/60),
[описание сессий сторонним клиентом](https://github.com/AchetaGames/Epic-Asset-Manager/blob/main/docs/api-map.md).

**Действие владельца лицензии.** Запросить у Epic ссылку на документацию или
письменное подтверждение для автоматического получения Linux ZIP 5.8.4
с бесплатного GitHub-hosted runner. Нужны разрешённый бэкенд выдачи, тип
зарегистрированного клиента, grant и scope, правила продления или ротации
и допустимый способ хранения состояния между запусками. До подтверждения
никаких Epic OAuth Secrets не требуется. Для отдельной ручной диагностики
владелец может получить свежую ссылку через портал Epic и заменить
`UE_DOWNLOAD_URL` в GitHub Settings → Secrets and variables → Actions.
Ссылку вводить только в поле секрета. Существующий `ue-zip-probe.yml` читает
метаданные по Range с ограничением 100 МиБ при ручном запуске на доверенной
`main`.

Проверка завершилась на условии допуска. Изменены только аудит и дорожная
карта. Модуль авторизации, поставщик ссылки, тесты ротации и новый workflow
остаются открытыми. Сетевой вход в Epic, Actions, скачивание движка и
компиляция не запускались.

### E-050 — независимое восстановление из приватного OCI-образа

31.12.2026. [Архитектура, расчёты и задания E-050.1–6](./E050_ANDROID_CI.md).
Повторно сверены только относящиеся к решению строки журналов трёх job и
исходники на `074fe88`. Блокер автоматической выдачи ссылки Epic остаётся
у прежнего варианта. Разделение импорта и восстановления по digest позволяет
проверять новую схему без автоматической авторизации Epic. По текущим условиям
GHCR хранение и трафик контейнерных образов бесплатны. Доступ из публичного
проекта может распространяться на форки, поэтому даже приватный пакет должен
содержать только зашифрованные данные. GitHub на момент проверки вернул
`protected=false` для main. Настройку прав проводить отдельно до секретов.

Проверены 10 регрессионных тестов и [автономная модель](../tools/e050_oci_model.py).
На 65 536 синтетических записях получены 33 обращения к 33 слоям с отдельным
индексом, полным SHA-256 и проверкой CRC. Отдельно проверены 299 959 записей
с виртуальным префиксом до смещения 39 719 625 912. Сеть и диск реальной
установки не моделировались. Изменены этот аудит, карта, документ решения
и локальный эксперимент. CI, движок, игровой код и параметры доступа не
изменялись. Следующий шаг — E-050.1, проверка небольшого синтетического
образа и доступа из чистого job. Условия лицензии, фактическое размещение,
извлечение, сборка и воспроизводимость APK остаются открытыми.

### E-050.1 — локальная подготовка теста приватного GHCR

Workflow `.github/workflows/e050-ghcr-fixture.yml` и адаптер
`tools/e050_ghcr_probe.py` используют готовые `make_image`, `Window`,
`IndexedWindow` и ZIP-индекс из OCI-модели. Локальный образ включает два
слоя данных и слой индекса. Размер синтетического ZIP 266 364 байта, OCI
объектов с манифестом 287 791 байт. Прошли исходная модель ZIP64 и пять
тестов адаптера `tools/test_e050_ghcr_probe.py`. Тесты покрывают сверку ZIP
по SHA-256, отказ при неверном ключе и модификации, повтор после неполного
GET, анонимный отказ и отсутствие передачи bearer на CDN. Сверены YAML,
ограничения jobs и синтаксис Bash. Реальный трафик, время, ACL и отказ
недоверенным refs ещё предстоит проверить.

Публичность репозитория подтверждена API. Защита main, приватность и
отсутствие наследования для тестового пакета, а также доступ к тестовому
environment не подтверждены. API показал `protected=false` и 404 для
пакета и environment. Настройки не изменялись. Следующий шаг — подготовка
владельцем изолированного пакета, ACL и environment по инструкции.
[Инструкция E-050.1](./E050_ANDROID_CI.md#e-0501--подготовка-владельцем-и-проверка-ghcr).

### E-050.1 — bootstrap синтетического пакета без Docker и PAT

Добавлен отдельный `.github/workflows/e050-ghcr-bootstrap.yml` поверх
`tools/e050_ghcr_probe.py` и существующей OCI-модели. Фиксированный пакет
`deadfallen/e050-oci-bootstrap-fixture`, публичный тестовый ключ и краткоживущий
GITHUB_TOKEN ограничены синтетической веткой адаптера. Защищённый workflow
с environment secret оставлен отдельно. Bootstrap допускает ручной запуск
владельцем на сверенной main. В jobs заданы только `packages: write` и
`packages: read` соответственно.

[Запуск №53002356773](https://github.com/DeadFallen/reflux-player-64/actions/runs/53002356773)
на `e0794a5` дошёл до HTTP 202 начала upload и остановился на проверке
Location до отправки файла. Адаптер сообщил 2 запроса, 0 отправленных и
517 прочитанных байт тел, 0,513 с. Метаданные тестового пакета вернули 404,
restore пропущен. Приватность, наследование и восстановление по сети
остаются открытыми. Содержимое Location и токены не выводились.

Регрессии на локальных данных покрывают синтетический режим с отдельным
фиксированным пакетом, SHA-256, CRC, неверный ключ, искусственный обрыв и
порчу. Проверено разрешение относительного Location от URI POST и остановка
перед PUT при неподходящем адресе. Всего 9 тестов. Исправление адреса
проверено локально. Следующий шаг при отдельной проверке CI — получить
подтверждение публикации и восстановить образ из read-only job. После
создания пакета проверить ACL через GitHub с телефона по инструкции.
[Инструкция и результаты bootstrap](./E050_ANDROID_CI.md#e-0501--bootstrap-из-github-actions).


### Повторный запуск E-050.1 — различие upload и uploads

[Запуск №53003255762](https://github.com/DeadFallen/reflux-player-64/actions/runs/53003255762)
на `ced2f11` остановился на проверке `upload location outside fixed package`.
Два запроса, 517 байт получено, 0 байт тела отправлено, 0,467 с.
Отдельный restore пропущен. Предыдущий сбой проверки origin/относительного
адреса сменился отказом на префиксе пути. Фактический Location не раскрывался.

Найден [опубликованный пример GHCR](https://gist.github.com/shizhMSFT/b77f2d7f993268a1bdd45a7462866906),
где Location использует `/blobs/upload/` вместо стандартного `/blobs/uploads/`.
Это основание поддержать обе формы в пределах фиксированного тестового
пакета и origin GHCR; фактическая форма ответа текущего запуска ещё не
подтверждена. Добавлена проверка недопустимых путей сессии и фрагментов.
Прошли 10 локальных тестов, включая singular Location, чужой пакет и
кодированный выход из пути. Полное восстановление, ACL и реальная загрузка
остаются открытыми. Следующая проверка — один новый workflow_dispatch на
main после исправления, не rerun прежнего SHA.


### E-050.1 — подтверждённая публикация и раздельная проверка приватности

[Запуск №53003617453](https://github.com/DeadFallen/reflux-player-64/actions/runs/53003617453)
на `bf920c0`: publish успешен, опубликован синтетический образ
287 791 байт по digest `sha256:7ea24b9b4fd29931b5741ef7c7ed8f790b05263d004c8e8e908bc1886ec112c3`.
10 запросов, 6,538 с. Restore на другом job получил manifest по digest,
затем отказался продолжать при анонимном HTTP 200. Metadata:
`package_visibility=public repository_link=source_repo inheritance=unverified`.
Публикация подтверждена, восстановление и приватность ещё нет.
Образ не содержал UE, реальных секретов или игровых данных.

[GitHub Docs](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)
уточняет, что опубликованный публичный пакет нельзя обратно сделать private.
Не добиваться приватности на существующем bootstrap-пакете. Для этого
фиксированного синтетического пакета раздельно проверить транспорт:
bootstrap-restore пропускает проверку анонимного отказа и сообщает
privacy_acceptance=pending; итоговый шаг выдаёт предупреждение, но не
завершает транспортный тест ошибкой из-за public. Защищённый режим
publish/restore для отдельного пакета остаётся строгим. В bootstrap
запрещено подставлять имя пакета или архив UE. Прошли 11 локальных тестов,
включая отделение bootstrap от проверки приватности.

Следующий запуск — один новый bootstrap (не rerun прежнего SHA). После
успешного восстановления на фикстуре отдельно создать новый личный пакет
с приватной видимостью и без наследования public-репозитория. Способ
проверки — однократная публикация синтетических данных с полномочиями
владельца (при необходимости отдельный PAT classic write:packages без
repo/delete, хранить и отзывать безопасно). Не считать факт создания
пакета через GITHUB_TOKEN достаточным: связанный с публичным проектом
пакет в нашем запуске оказался public. До любого импорта UE подтвердить
private, отключение наследования, ACL и отказ анонимного чтения; не
публиковать UE даже в зашифрованном виде в публичный тестовый пакет.
Владельцу пока не требуется создавать PAT или изменять настройки.
E-050.1 в целом открыт, E-050.2 не начат.

### E-050.1 — подтверждённое восстановление bootstrap

[Запуск №53004948802](https://github.com/DeadFallen/reflux-player-64/actions/runs/53004948802) на `dd3e43a`: оба независимых Ubuntu jobs завершились успешно.

- Manifest: `sha256:c8a759511f6b35afa96b45574d50d28a1314afcfc3e4e702ec424aedc372a8e4`.
- Publish: 287 791 байт, 10 запросов, 6,418 с; restore: 16 запросов, 820 852 байта прочитанных тел, 1,548 с.
- ZIP 266 364 байта, SHA-256 и ZIP CRC подтверждены; два слоя данных, один индексный слой, пик кэша 266 364 байта.
- Неверный ключ, изменённый слой и обрыв после 64 байт отклонены; повторное полное чтение после обрыва подтверждено.
- Пакет остаётся public, связан с исходным репозиторием, наследование не проверено. Это доказательство транспорта, не приватности, пропускной способности при размере UE или соответствия лицензии.

Перед отдельным закрытым тестом запрос ветки main через GitHub API показал `protected=false` на `dd3e43a`. Строгий workflow требует `github.ref_protected`; новый запуск без настройки владельцем защиты main не выполнит проверочные jobs. Сначала защита main и ограничение environment выбранной веткой; затем создание отдельного private-пакета, проверка ACL и только синтетический тест. Не загружать движок. E-050.1 остаётся открытым, E-050.2 не начат.

### E-050.1 — подготовка проверки отдельного приватного пакета

На базе успешного bootstrap добавлен
`.github/workflows/e050-ghcr-private-fixture.yml` для
`deadfallen/e050-oci-private-fixture`. Режим seed создаёт синтетический
пакет с временным PAT владельца без привязки через GITHUB_TOKEN.
После проверки видимости, наследования и ACL владельцем режим verify
использует отдельный credential на чтение и свежий runner. Анонимный
доступ и токен исходного публичного репозитория проверяются отрицательно
до расшифровки. Синтетический ключ и публичный bootstrap сохранены.
Повторный запуск публичного bootstrap не нужен.

Владелец сообщил об отключении автоматического наследования для новых
пакетов. GitHub API подтвердил `protected=true` на main и вернул 404
для отдельного пакета и environment. Аттестация настроек конкретного
пакета и факт отказа для форков остаются открытыми. Прошли 13 локальных
тестов `tools/test_e050_ghcr_probe.py`, проверены YAML и Bash. Новые
сетевые задания не запускались. Следующий шаг — подготовить environment
и пройти seed, затем осмотреть ACL по инструкции.
[Настройка владельцем](./E050_ANDROID_CI.md#e-0501--отдельный-приватный-пакет).

### E-050.1 — сверка опубликованного приватного workflow

Ручной .github/workflows/e050-ghcr-private-fixture.yml уже находится в main
с коммита 318e669. API и аннотации подтвердили успешные
[seed](https://github.com/DeadFallen/reflux-player-64/actions/runs/53120244687)
и [verify](https://github.com/DeadFallen/reflux-player-64/actions/runs/53121257076).
На отдельном runner прошли восстановление по digest, SHA-256 и ZIP CRC.
Анонимное чтение manifest и blob вернуло 401/401, чтение токеном исходного
репозитория — 404/403. Владелец ранее подтвердил Private, отсутствие
наследования и пустой Manage Actions access. Прямой запрос текущей
интеграции к метаданным приватного пакета вернул 403 из-за отсутствия
read:packages.

Новая сверка GitHub API подтвердила protected=true на main. В environment
e050-ghcr-private есть единственное правило deployment — main типа branch.
Это подтверждает конфигурацию. CI-проверка из другого ref или форка и
независимая ревизия Dot остаются открытыми. Прошли 13 локальных тестов
адаптера. Workflow, пакеты и разрешения не менялись. Повторный CI,
загрузка UE и сборка не выполнялись.

### E-050 — независимая сверка статусов 2027-01-01

Успех dry-run UE 5.8.4 подтверждён статусом job и журналом [53122616250](https://github.com/DeadFallen/reflux-player-64/actions/runs/53122616250); профиль и остаток диска приведены в [записи E-050.2](./E050_ANDROID_CI.md#e-0502--успешный-dry-run-2027-01-01). В E-050.3 опубликованы Linux NDK и активный ручной workflow; bash -n прошёл для обоих скриптов. ABI, экспорты и зависимости ещё не подтверждены реальной сборкой. См. [подробную сверку E-050.3](./E050_ANDROID_CI.md#e-0503--сверка-актуального-main-2027-01-01). Целевая среда Ubuntu; отдельно macOS не тестировать. Обновлены чекбоксы карты по подтверждённым подзадачам. UE, CI и APK не запускались; ни игровой код, ни workflow не менялись.

### E-050.3 — Android SDK вне PATH, ARM64 ELF и Linux-упаковка

Сбой run 53135719084 устранён. Скрипт обнаруживает sdkmanager в SDK и
проверяет NDK 27.2.12479018. В [CI 53136167251](https://github.com/DeadFallen/reflux-player-64/actions/runs/53136167251)
прошли поиск CLI, установка NDK, Linux NativeAOT и сборка ASTC/video.
Все три ELF подтверждены как AArch64 DYN, обязательные экспорты присутствуют,
зависимости ограничены публичными Android библиотеками и все сегменты LOAD
соответствуют 16 КиБ. Детали и команды зафиксированы в
[профиле CI](./E050_ANDROID_CI.md#e-0503--успешная-сборка-трёх-android-arm64-библиотек).

Linux-упаковщик добавлен отдельным скриптом. Три локальные проверки покрыли
поиск sdkmanager вне PATH, ABI/содержимое упаковки на фикстуре и отказы
ELF при неверном выравнивании и зависимости. Реальный APK закрывается
после подготовки UE и проверки Linux Turnkey/UAT. Игровые исходники,
графические настройки и путь упаковки macOS не менялись.

### E-050.1 — приоритет незакрытых условий, ревизия и тест ref (2027-01-01)

По решению владельца предшествующие доступные условия E-050.1/E-050.2 и исправления E-050.3 имеют приоритет перед импортом UE. Независимо проверен исходный код private fixture и адаптера GHCR; добавлен ручной workflow `e050-environment-ref-denial.yml` без секретов, токенов, checkout и компиляции. Синтаксис YAML и Bash, guard ветки проверены. Условия и критерии отказа до runner зафиксированы в [профиле CI](./E050_ANDROID_CI.md#e-0501--независимая-ревизия-исходников-и-отрицательный-тест-ref-2027-01-01). Реальный отказ на другой ветке и изоляция форка пока не проверены, итоговая приёмка открыта. Следующий шаг — один ручной отрицательный тест на временной ветке e050-ref-denial. Игровой код, права environment, реальные ключи и UE не менялись; CI не запускался.

### E-050.3 — проверки APK до импорта UE

Устранены три замечания независимой ревизии Linux-упаковщика. Общий ELF
контроль применяется ко всем .so из APK, включая libUnreal и дополнительные
библиотеки. Для трёх Reflux .so проверяются SHA-256 снимка входов до UAT
и точного результата llvm-strip --strip-unneeded. Каталог публикации Linux
выводится из состояния предыдущего запуска до preflight. Прежние APK
перемещаются в Saved, новый публикуется только после проверок.

Четыре локальных теста прошли. GNU readelf испытан на искусственных ELF,
упаковка и сбои на фикстуре. Подтверждены отказ при старой библиотеке,
неверном ABI, нарушении выравнивания libUnreal и отсутствии входных
инструментов. Новый CI не запускался. Реальный UAT и APK остаются открытыми.
[Подробности проверки](./E050_ANDROID_CI.md#e-0503--устранение-замечаний-по-linux-упаковщику).

### E-050.4/E-050.5 — фикстуры восстановления и контроля места

Реализованы восстановление дерева из доступного ZIP64 с проверкой SHA-256
перед публикацией и контроль блоков и inode. Linux-упаковщик применяет
watchdog к UAT и крупным операциям с APK/OBB. Одиннадцать локальных тестов
прошли. Наблюдаемые пики реального UE и готовность GHCR restore этим не
подтверждены. [Профиль CI и команды](./E050_ANDROID_CI.md#e-0504e-0505--локальное-восстановление-и-контроль-диска).

### E-050.4 — локальная проверка чтения OCI по digest

Потоковый writer и reader в `tools/e050_layer_stream.py` связаны с
ZIP64-восстановлением. Локальный транспорт подтвердил пятью тестами
проверки целостности и аутентификации, последовательное чтение с
ограниченным временным файлом, повтор короткого слоя и публикацию дерева
после сверки полного ZIP. Сетевой импорт и реальный пакет UE не
использовались. [Профиль CI](./E050_ANDROID_CI.md#e-0504--oci-writer-и-reader-на-локальном-транспорте).

### E-050.4 — готовность локального транспортного и Turnkey-путей

Добавлен E-050.4 CLI приватного OCI для доступного локального ZIP и
восстановления по закреплённому digest. Публичный bootstrap сохраняет
старое поведение. Локально проверены три сценария приватного транспорта
и 13 регрессий синтетического GHCR. Linux-упаковщик заграждает BuildCookRun
проверкой Turnkey VerifySdk. Четыре теста упаковщика прошли, включая
отказ при невалидном или неизвестном Android SDK. Реальный импорт требует
проверенного закрытого пакета, разрешённого доступа к ZIP и независимой
сверки по карте. [План и команды](./E050_ANDROID_CI.md#e-0504--закрытый-транспорт-и-проверка-turnkey).

### E-050.4 — подготовлен защищённый импорт и синтетический seed

Владелец разрешил разовый импорт UE в закрытый GHCR. Подготовлен отдельный
ручной workflow с неизменяемым именем пакета и двумя фазами. Seed не читает
UE и не использует встроенный токен для создания пакета. Import требует
подтверждённый ACL и проверенный SHA main, затем выполняет скачивание без
редиректов с проверкой ETag, длины и бюджета диска. Четыре локальных теста
и YAML/Bash прошли. API не позволил создать защищённый environment
(403 Resource not accessible by integration). Владелец создал окружение,
API подтвердил допуск только для ветки main.
[Инструкция для первого запуска](./E050_ANDROID_CI.md#e-0504--ручной-seed-и-импорт-официального-zip).

Ручной seed на `1faec00` создал `deadfallen/reflux-player-ue-584`
только с синтетической фикстурой. GitHub подтвердил `private` и отсутствие
привязки к репозиторию. Анонимные запросы токена, манифеста и слоя получили
HTTP 401. Фаза импорта пропущена. После seed владелец подтвердил в Package
settings приватную видимость, выключенное наследование, прямой доступ
только владельцу и пустой Manage Actions access. Проверка ACL закрыта
по подтверждению владельца. До импорта требуется независимая сверка SHA.
[Run 53217590263](https://github.com/DeadFallen/reflux-player-64/actions/runs/53217590263).

### E-050.4 — допуск Android-компонентов перед OCI PUT

После замечания владельца добавлена проверка фактически скачанного ZIP
перед первым OCI PUT. Ранее размер и SHA-256 не давали сведений о составе
платформы. Импорт переиспользует ZIP64-индекс и анализ версий, Linux
инструментов, Android/ASTC-модулей, Android ARM64 Development receipts,
их зависимостей и Core.precompiled. Регрессии локального CLI подтверждают
отказ без записи в реестр даже при правильной контрольной сумме
неполного архива. Прошли 25 локальных тестов импорта, ZIP-анализа,
потокового OCI и восстановления. Реальный архив не скачивался,
прежний dry-run не повторялся. Допуск по метаданным и запуск UE проверяются
раздельно. Перед реальным импортом требуется независимая ревизия
актуального SHA main.

### E-050.4 — успешный импорт UE 5.8.4 в приватный GHCR

Владелец подтвердил независимую ревизию `a0aa69d` и настройку
окружения `e050-ue-import`. Запущена одна ручная фаза `import` на
защищённой main. Job 164994498950 отработал за 30 мин 9 с.
Проверка владельца, ACL и ревизии успешна. Получение ZIP заняло 7 мин 32 с.
Шаг проверки Android-компонентов и записи зашифрованных слоёв и
манифеста занял 22 мин 31 с и завершился успешно. `seed` пропущен.
Рабочий тег образа — `linux-584-53278179956`.

GitHub API подтвердил статусы и время. По переданному владельцем Summary
`android_components_verified=true`. Digest манифеста и SHA-256 ZIP
закреплены в [lock](../ci/android-build.lock). На этапе публикации OCI
минимум составил 50 732 584 960 свободных байт и 18 408 490 inode.
Относительно начала этого этапа занятость выросла на 536 887 296 байт
и 1 inode. Этап начался с уже скачанным ZIP. Восстановление по digest,
измерение его пика и Turnkey остаются открытыми.
[Run 53278179956](https://github.com/DeadFallen/reflux-player-64/actions/runs/53278179956).

### E-050.4 — подготовлен ручной restore и VerifySdk

Владелец сообщил о создании токена `Reflux_UE_Read`. Добавлен ручной
workflow с отдельным окружением для read-only PAT и ключа, чтением
образа по lock и замерами блоков, inode и RAM. Установка API 36 и
Build Tools 36.0.0 переиспользует поиск SDK Manager из E-050.3.
Turnkey запускается без доступа к PAT и ключу и требует Android
`Status=Valid`. Локально прошли 14 тестов SDK, упаковщика, транспорта
и восстановления, синтаксис Bash и YAML и статическая проверка
ограничений workflow. Создание окружения через API вернуло HTTP 403.
UE не загружался, CI не запускался.
[Настройка окружения](./E050_ANDROID_CI.md#e-0504--холодное-восстановление-и-linux-turnkey).
