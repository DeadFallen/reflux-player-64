# Reflux Player — дорожная карта Android и EGL

Дата: 2026-12-30  
Репозиторий: `DeadFallen/reflux-player-64`  
Базовая ветка: `main`  
Связанный аудит: [ANDROID_EGL_AUDIT.md](./ANDROID_EGL_AUDIT.md)

## Текущий статус работ (2027-01-01)

**Готово на уровне исходного кода и документации:** серии E-029–E-046, включая безопасное сокращение повторных обновлений позы/материалов и диагностические измерения UI, Camera, Femme MediaPlayer, Firefly, Sprite и Board Tick. E-046 (телеметрия ADGBoard) реализована и задокументирована.

**Не считать завершённым:** Android ARM64 build и проверка на Redmi 14C для изменений E-032–E-046 ещё не подтверждены. Нет нового device capture после этих изменений, поэтому достижение 24 FPS и фактический прирост производительности не доказаны.

**Следующий обязательный рубеж:** собрать один согласованный Android ARM64 build, затем снять повторяемые gameplay captures при 100% render scale и сопоставить `speed`, `ui-tick`, `camera-tick`, `media-tick`, `firefly-tick`, `sprite-tick`, `board-tick` и системные MediaCodec/BufferQueue логи. Визуальное качество не снижать.

**E-050 (2027-01-01):** [План CI Android ARM64](./E050_ANDROID_CI.md). Целевая среда разработки и сборки — бесплатный Ubuntu x86_64 в GitHub Actions. Поддержка и тестирование macOS не входят в текущий объём работ; существующие пути без необходимости не удалять.

- **E-050.1:** транспорт и приватная синтетическая фикстура подтверждены ([seed](https://github.com/DeadFallen/reflux-player-64/actions/runs/53120244687), [verify](https://github.com/DeadFallen/reflux-player-64/actions/runs/53121257076)); защита main и правило environment проверены по API. Ревизия исходников приватной фикстуры выполнена. Подготовлен отрицательный тест deployment policy на временной ветке `e050-ref-denial`; фактический отказ подтверждён run 53194909016; изоляция форка подтверждена run 53196942529; итоговая приёмка синтетической фикстуры завершена, production-безопасность проверяется отдельно. Временные PAT и секреты удалены по сообщению владельца.
- **E-050.2:** [dry-run UE 5.8.4](https://github.com/DeadFallen/reflux-player-64/actions/runs/53122616250) успешен. Проверены метаданные Linux Installed Build, Android ARM64 Development/ASTC, 29/29 разрешённых модулей, 6/6 обязательных файлов. Профиль 294 244 файла, 76 860 448 768 байт (с учётом каталогов); расчётный остаток 20,06 ГиБ от исторических 91,64 ГиБ. ZIP целиком не скачивался. Секрет UE_DOWNLOAD_URL удалён владельцем; повторный dry-run не требуется. Работоспособность UAT/Turnkey и фактический пиковый бюджет ещё не подтверждены. По решению владельца отдельная проверка лицензии исключена из технической дорожной карты; применимые условия Epic сохраняют силу.
- **E-050.3:** исправлен поиск Android Command-line Tools. [Ubuntu CI](https://github.com/DeadFallen/reflux-player-64/actions/runs/53136167251) собрал NativeAOT и две C/C++ библиотеки, подтвердил AArch64, зависимости, обязательные экспорты и PT_LOAD с выравниванием 16 КиБ. Три замечания по Linux-упаковщику устранены и проверены локально. Готово для независимой ревизии. Реальный APK остаётся открыт до готовности UE и проверки Linux Turnkey/UAT.
- **E-050.4–E-050.6:** реальный импорт UE 5.8.4 в приватный GHCR прошёл на проверенном SHA `a0aa69d`. Digest манифеста и SHA-256 ZIP из Summary закреплены в lock. Следующий шаг — холодное восстановление с измерением пика диска и Linux Turnkey. Готовый APK и повторяемость сборки открыты. Цель остаётся 24 FPS при 100% render scale на Redmi 14C. [Run 53278179956](https://github.com/DeadFallen/reflux-player-64/actions/runs/53278179956)

**E-049:** [Протокол P0 и запрос FrameTimeline](./ANDROID_EGL_AUDIT.md#11-e-049--воспроизводимый-baseline-по-frametimeline) подготовлены. Проверена математика на SQLite. Проверка Perfetto и замеры на телефоне открыты.

**E-048:** Android config/Java integration audit завершён; EGL probes не найдены, текущие renderer CVars не менялись. Следующий шаг — выбрать hook в UE GLES context creation на основном GameActivity runtime.

**E-047:** существующие profiler hooks и ограничения отчёта разобраны по исходникам; это закрывает только source-audit подзадачу. Runtime baseline, percentiles, валидность GPU timing и EGL/GLES device strings остаются неподтверждёнными.
## Цель

Текущий пользовательский приоритет уточнён: приложение работает, но FPS низкий. Целевой GPU уточнён: ARM Mali-G52 MC2. Основная ближайшая задача — найти и устранить измеренный bottleneck GLES/EGL на Mali. Проверка совместимости остаётся обязательной защитой от регрессий, но не должна вытеснять performance profiling. Adreno-only пути не переносить.

Подготовить стабильную и производительную Android ARM64-сборку Reflux Player для смартфонов. Главный графический путь разработки и проверки — **OpenGL ES 3.1 через EGL**. Vulkan не является целью ближайших этапов и не должен отвлекать ресурсы от EGL.

Критерий успеха — не максимальный FPS в одном тесте, а предсказуемая работа: корректная картинка и материалы, отсутствие исчезающих объектов, зависаний и утечек, приемлемые frame-time и расход памяти, корректное восстановление после сворачивания и повторного запуска.

## Правила разработки

1. Работать в этом репозитории. Межрепозиторные изменения не начинать без документированного технического основания.
2. Перед изменением зафиксировать проблему, место в коде, воспроизводимость и ожидаемый эффект.
3. Не оптимизировать по догадкам. Для производительности сначала собирать baseline, затем менять одну подсистему за раз.
4. Не ухудшать стабильность ради среднего FPS. Проверять p95/p99 frame-time, память и длительные сценарии.
5. Не запускать GitHub Actions для каждого небольшого изменения. Предпочитать локальные дешёвые проверки; тяжёлые CI-сборки объединять.
6. Не добавлять в репозиторий игровые ресурсы, дампы или другие материалы, которые не должны распространяться. Сохранять проверки чистоты репозитория.
7. Каждую завершённую задачу и результат тестирования записывать в `docs/ANDROID_EGL_AUDIT.md` и/или профильный документ.
8. Чекбоксы задач в дорожной карте обновлять вместе с работой: ставить `[x]` только после фактического выполнения и проверки соответствующего пункта; незавершённые, частично выполненные и ожидающие device/build verification пункты оставлять `[ ]`. Статус исходного кода и статус runtime-проверки отмечать раздельно.
9. Не считать APK build доказательством runtime-совместимости GLES. Обязательна проверка на устройстве.
10. Vulkan не менять, кроме случаев, когда это необходимо для общего кода или предотвращения регрессии.

## Что известно на старте

Подтверждено первичным осмотром исходников и конфигурации:
- Android target включает GLES 3.1, но OpenGL описан как экспериментальный путь; в текущей конфигурации Vulkan остаётся основным/стандартным путём.
- Android packaging script исключает `M_DG_Dof` из проверки GLES из-за ошибки компиляции шейдера; README указывает на отсутствие фонового DOF blur в OpenGL.
- Настройки теней включают высокие значения (в том числе разрешение 2048 и до четырёх CSM cascades). Это кандидат на профилирование, но пока не доказанное узкое место.
- В `DGAssets.cpp` есть LRU-подобный low-memory режим с лимитом удерживаемых изображений 96 MiB; автоматическое включение завязано на порог физической памяти около 4700 MiB.
- Видеопуть Femme использует две MediaPlayer/MediaTexture и переключение front/back после появления кадра. GPU output path Electra включён только для Adreno; переносить его на Mali без проверки нельзя.
- Android native build scripts привязаны к macOS NDK toolchain, а полный package script ожидает UE 5.8, Java 21, Android SDK/NDK.
- Обнаруженный workflow ограничен сборкой нативной ASTC-библиотеки; полноценная Android APK сборка требует локальной UE-среды.

Дополнительные направления из глубокого исследования, которые требуют проверки перед изменениями:
- конвертер формирует крупные пакеты порядка 1.3–1.7 GB; фактический peak memory, время и профиль операций необходимо повторно измерить;
- Importer имеет потенциальные возможности распараллеливания ASTC/video/IO и потоковой упаковки;
- не подтверждённое тестовое покрытие и отсутствие CI для Importer следует проверить по всей структуре решения;
- утверждение о невидимости Femme Soule в обоих графических режимах нужно воспроизвести на текущем commit и отделить от проблемы GLES;
- SourceLink, форматирование, тесты и зависимости оценивать без массового обновления пакетов.

### Зафиксированная конфигурация сборки (source-level, 2026-12-31)

Текущий HEAD на момент фиксации: `5703e18d80e65dedcf02b9e8aa6198a630d75f61`. По `Player/Tools/package_android.sh` и `Player/Config/DefaultEngine.ini`: Unreal Engine 5.8; NDK `27.2.12479018`; Java 21; Android min SDK 29 / target SDK 36; ARM64 включён, x86_64 выключен; ES 3.1 и Vulkan включены; ASTC; данные упаковываются внутрь APK; package name `com.refluxplayer.app`. Скрипт упаковки рассчитан на macOS и использует Android SDK из `~/Library/Android/sdk`.

Это фиксация требований/значений в репозитории, а не доказательство того, что конкретный APK был собран именно этими установленными версиями. Точные версии SDK Build Tools, фактический JDK/NDK/UE install и build log ещё не приложены, поэтому родительский пункт остаётся незавершённым. Устройствовая EGL/GLES-строка, extensions и фактический surface format в исходниках не зафиксированы и требуют runtime capture.

## Этап 0. Baseline и воспроизводимость

**Приоритет: P0 · Блокирующий для performance-изменений**

Поскольку приложение уже запускается, baseline в первую очередь должен объяснить низкий FPS, а не повторно доказывать базовую совместимость.

Задачи:
- [ ] Зафиксировать точный commit и фактически использованное окружение Android-сборки.
  - [x] Зафиксирован текущий исходный commit репозитория: `5703e18d80e65dedcf02b9e8aa6198a630d75f61`.
  - [x] Зафиксированы объявленные проектом параметры: UE 5.8; NDK 27.2.12479018; Java 21; Android min SDK 29 / target SDK 36; ARM64 включён, x86_64 выключен; ES 3.1 и Vulkan включены; ASTC; данные упаковываются внутрь APK; package name `com.refluxplayer.app`.
  - [ ] Подтвердить фактически установленные SDK/build-tools и точные версии Java/NDK/UE на машине, которой собран тестируемый APK; приложить build log/metadata.
- [ ] Зафиксировать EGL/GLES renderer, vendor, version, extensions и фактический формат поверхности на целевом устройстве.
  - [x] Проверить AndroidEngine.ini, DeviceProfiles и проектные Android Java sources на существующие EGL/GLES/surface hooks (E-048); подтверждено, что текущего project-side capture нет.
- [x] По исходникам инвентаризировать существующие runtime profiling hooks и доступные report/export entry points (E-047; см. аудит, раздел 9).
- [x] Определить повторяемые тестовые сцены и сценарии: холодный запуск, вход в комнату, диалог/Femme, воспроизведение видео, смена сцен, сворачивание/возврат, длительный прогон.
- [ ] Снять baseline: FPS и frame-time p50/p95/p99, Game/Render/RHI thread, GPU time (если доступен), RSS/PSS, память после загрузки и после переходов, shader compile/warm-up, время загрузки.
- [ ] Сохранить минимальные логи и результаты в документации без игровых файлов и приватных данных.
- [ ] Разделить проблемы, воспроизводимые на GLES, проблемы общего игрового кода и проблемы конкретного устройства/драйвера.

Выход этапа: воспроизводимый набор тестов и таблица baseline. Пока baseline не получен, значения качества/теней/кэша не менять ради предполагаемого ускорения.

## Этап 1. EGL/GLES совместимость и корректность изображения

**Приоритет: P1 · Защита от регрессий и точечное исправление проблем, мешающих FPS/работе**

Задачи:
- [ ] Инвентаризировать все материалы и шейдерные permutation, используемые на Android GLES 3.1.
- [ ] Составить список compile errors, warnings, fallback и отключённых материалов; проверить, не ограничивается ли проблема только `M_DG_Dof`.
- [ ] Разобрать `M_DG_Dof`: определить минимальную причину ошибки GLSL ES, оценить исправление материала/шейдера и безопасный fallback.
- [ ] Воспроизвести исчезновение Femme Soule на текущем build. Проверить material instances, opacity/masked/translucency, depth, skeletal mesh sections, texture bindings и порядок инициализации.
- [ ] Проверить UI, комнату, персонажей, освещение, тени, post-process и переходы между сценами на GLES.
- [ ] Проверить поддержку требуемых GLES extensions/capabilities и поведение при их отсутствии; не предполагать наличие расширений по модели GPU.
- [ ] Проверить создание и пересоздание EGL surface/context при pause/resume и смене поверхности.
- [ ] Добавить понятную диагностику GLES renderer/capabilities и ошибок создания ресурсов.

Критерии готовности:
- Нет известных пропадающих ключевых объектов и критичных material fallback в базовых сценариях.
- Нет ошибок компиляции используемых GLES материалов, кроме документированных и функционально заменённых исключений.
- Холодный запуск и переходы не приводят к чёрному экрану, зависанию или потере контекста без восстановления.

## Этап 2. Профиль рендеринга и frame pacing

**Приоритет: P0 · Главная оптимизация после минимального baseline**

Задачи:
- [ ] Измерить стоимость shadow passes и проверить текущие `r.ShadowQuality`, `r.Shadow.MaxResolution`, `r.Shadow.MaxCSMResolution`, `r.Shadow.CSM.MaxCascades`.
- [ ] Измерить post-process и DOF; определить GLES-совместимую замену отсутствующему DOF blur, если эффект важен.
- [ ] Проверить overdraw, прозрачные материалы, количество draw calls, state changes и render-target bandwidth.
- [ ] Проверить разрешение внутреннего рендера, screen percentage и динамическое разрешение на реальных устройствах.
- [ ] Проверить FPS cap, VSync и frame pacing на 60/90/120 Hz дисплеях. Не вводить жёсткий лимит без измерений и проверки плавности.
- [ ] Сформировать отдельный Android GLES scalability profile с консервативными значениями по умолчанию и возможностью масштабирования на более мощных смартфонах.
- [ ] Сравнивать каждое изменение с baseline, включая p95/p99 frame-time и визуальное качество.

Критерии готовности:
- Выявлены и устранены подтверждённые самые дорогие GPU/CPU участки.
- Нет ухудшения стабильности, артефактов и неприемлемой потери визуального качества.
- Профиль не завязан на один конкретный GPU vendor.

## Этап 3. Память, текстуры и жизненный цикл ресурсов

**Приоритет: P1**

Задачи:
- [ ] Разобрать полный жизненный цикл `DGAssets`: загрузка, GPU upload, освобождение BulkData, LRU eviction, повторная загрузка и очистка при смене сцены.
- [ ] Проверить корректность оценки размера текстур с учётом mip levels, форматов и реального GPU allocation.
- [ ] Снять RSS/PSS и доступную память Android на разных стадиях, а не только объём физической RAM устройства.
- [ ] Проверить текущий порог low-memory около 4700 MiB и лимит `LowKeep=96 MiB` на целевых смартфонах.
- [ ] Оценить адаптивный бюджет кэша с учётом доступной памяти/сигналов memory pressure. Не менять пороги без измерений.
- [ ] Проверить реакцию на Android `onTrimMemory`/системное давление памяти, если текущая интеграция это позволяет.
- [ ] Исключить удержание старых текстур/MediaTexture после переходов и повторных открытий.
- [ ] Проверить текстурные форматы и mip streaming на GLES; не делать предположений о поддержке ASTC только по наличию энкодера в Importer.

Критерии готовности:
- Нет монотонного роста памяти при повторении тестового цикла.
- Переходы между сценами не оставляют ненужные ресурсы.
- Eviction не создаёт постоянных повторных загрузок и заметных frame-time spikes.

## Этап 4. Видео, MediaCodec и Femme lifecycle

**Приоритет: P1**

Задачи:
- [ ] Разобрать `DGFemme.cpp`, настройки `DefaultDeviceProfiles.ini` и фактический путь Media Framework/Electra на Android.
- [ ] Проверить first-frame latency, переключение front/back, отсутствие кадров, таймауты и очистку декодеров.
- [ ] Прогнать длительное видео, несколько последовательных роликов, loop, pause/resume, смену сцен во время декодирования.
- [ ] Проверить разные разрешения, частоты кадров и кодеки, реально используемые в пакетах.
- [ ] Отдельно проверить GLES texture sampling/цветовое пространство/формат видеокадра и синхронизацию MediaTexture.
- [ ] Не включать Adreno-only GPU output path на Mali/PowerVR без отдельного доказательства совместимости.
- [ ] Проверить, что видео и текстуры не создают дублирующие буферы сверх необходимого.

Критерии готовности:
- Нет чёрного/застывшего видео, пропусков первого кадра и накопления памяти в повторяемых сценариях.
- Корректное восстановление после pause/resume и смены сцены.

## Этап 5. CPU, потоки и Android lifecycle

**Приоритет: P2**

Задачи:
- [ ] Профилировать Game/Render/RHI/worker threads; найти блокировки, ожидания и синхронные операции на критическом пути.
- [ ] Проверить загрузку ресурсов и shader warm-up на предмет блокировок главного потока.
- [ ] Проверить Android pause/resume, уничтожение Activity/process, повторное создание surface и восстановление состояния.
- [ ] Проверить сохранения и безопасное завершение: что происходит при сворачивании, нехватке памяти и принудительном завершении процесса.
- [ ] Проверить touch input, разрешение, aspect ratio, ориентацию и поведение UI на мобильном экране.
- [ ] Добавлять фоновые операции только там, где API UE допускает это; UObject и GPU resource operations выполнять на корректных потоках.

Критерии готовности:
- Нет deadlock/race при переходах и восстановлении.
- Нет длительных блокировок главного потока, подтверждённых профилером.
- Сохранения и повторный запуск имеют документированное поведение.

## Этап 6. Reflux Importer: скорость, память и надёжность пакета

**Приоритет: P2 · Отдельный компонент, но важен для Android-доставки**

Задачи:
- [ ] Снять профиль времени и peak memory для полного пакета (ориентиры 1.3–1.7 GB из имеющихся заметок нужно перепроверить).
- [ ] Найти участки, где целые файлы/пакеты/текстуры удерживаются в памяти вместо потоковой обработки.
- [ ] Разделить pipeline на стадии чтения, декодирования, ASTC encoding, video processing и упаковки; измерить каждую стадию.
- [ ] Проверить ограниченный параллелизм ASTC/video по CPU и памяти. Не использовать безлимитный `Parallel.ForEach`; ввести backpressure и cancellation.
- [ ] Проверить временные файлы, атомарное завершение пакета и восстановление/очистку после ошибок.
- [ ] Добавить тесты для распознавания входной структуры, конфигов, некорректных архивов, повреждённых файлов и путей traversal.
- [ ] Проверить логи: понятное сообщение для пользователя плюс диагностическая причина/stack trace в import.log.
- [ ] Сравнить ASTC presets по времени, размеру и визуальному качеству на выборке; не менять формат без проверки совместимости Player.
- [ ] Проверить SourceLink настройки в `Directory.Build.props`; включать только если это действительно работает с текущим SDK/CI и не нарушает воспроизводимость.

Критерии готовности:
- Пиковая память и длительность конвертации измеряются и воспроизводимы.
- Параллелизм не вызывает OOM и не портит выходной пакет.
- Тесты подтверждают целостность пакета и корректную обработку ошибок.

## Этап 7. Качество кода, тесты, зависимости и CI

**Приоритет: P2**

Задачи:
- [ ] Инвентаризировать существующие тестовые проекты и workflow, прежде чем утверждать, что тестов нет.
- [ ] Добавить недорогой CI для Importer: restore, build, unit tests, форматирование/анализ только затронутых файлов.
- [x] Исследовать цепочку Android ARM64 и подготовить план GitHub Actions с минимальными зависимостями (E-050).
- [x] Реализовать автономный preflight и оценить стандартный GitHub-hosted Mac по манифесту образа (E-050).
- [x] Опубликовать ручной workflow и отправить запрос на диагностику macos-26 (E-050).
- [x] Выполнить один диагностический workflow Ubuntu с очисткой и проверкой SHA-256 без компиляции.
- [x] Оценить перенос скриптов и раздельное кэширование Android ARM64 библиотек на Linux.
- [x] Зафиксировать данные запуска №52956660008 в байтах — before_bytes=91104145408, after_bytes=98411638784, reclaimed_bytes=7307493376, post_checkout_bytes=98396491776.
- [x] Получить каталог ZIP64 в пределах 100 МиБ и сверить состав по именам (45,03 МиБ, 299 959 файлов).
- [x] Сопоставить расчётный пик обычной распаковки 109,42 ГиБ с бюджетом 91,64 ГиБ.
- [x] Реализовать dry-run профиля и сверку Android-модулей и receipts, проверить на искусственных ZIP и ZIP64.
- [x] Сохранять подтверждённые зависимости и раздельно учитывать ссылки в ZIP и в профиле.
- [x] Проверить локальную модель чтения зашифрованных слоёв с ZIP64 и отдельно 299 959 записей с 64-битными смещениями (E-050).
- [x] Подготовить ручной workflow и проверить локально адаптер GHCR на синтетическом OCI (E-050.1).
- [x] Подготовить ручной bootstrap синтетического пакета через GITHUB_TOKEN и проверить код на фикстуре (E-050.1).
- [x] Подтвердить публикацию синтетического bootstrap-образа в GHCR (E-050.1, запуск 53003617453).
- [x] Подтвердить восстановление bootstrap по digest во втором job (E-050.1, запуск 53004948802).
- [x] Подготовить ручной workflow отдельного приватного пакета и локально проверить отказ токену публичного репозитория (E-050.1).
- [x] Подтвердить приватность, ACL, отказ анонимного доступа и доступа GITHUB_TOKEN исходного репозитория, восстановление закрытой фикстуры (E-050.1, seed 53120244687, verify 53121257076).
- [x] Отозвать временные PAT и удалить секреты записи/чтения (подтверждение владельца).
- [x] Сверить через API защиту main и единственную политику deployment для ветки main в environment закрытой фикстуры (E-050.1).
- [x] Выполнить независимую ревизию исходников приватной фикстуры и подготовить безопасный ручной тест deployment policy без секретов (E-050.1).
- [x] Подтвердить отказ environment в допуске job из другого ref до выделения runner (E-050.1, run 53194909016).
- [x] Подтвердить изоляцию форка собственным GITHUB_TOKEN и завершить итоговую независимую приёмку безопасности синтетической фикстуры (E-050.1, run 53196942529).
- [x] Проверить dry-run на реальном UE 5.8.4 по Range и зафиксировать состав и размер профиля (E-050.2, запуск 53122616250).
- [x] Рассчитать предварительные пороги дискового допуска импорта и восстановления (E-050.2).
- [x] Проверить безопасную запись ZIP64 и контроль блоков/inode при восстановлении и упаковке на локальных фикстурах (E-050.4/E-050.5).
- [ ] Измерить фактический пик блоков/inode на восстановлении и упаковке с UE (E-050.4/E-050.5).
- [ ] Подтвердить фактическую работоспособность Android-инструментов UE после импорта (E-050.4).
- [x] Добавить выбор Linux NDK в tools/build_android.sh и native/build.sh; проверить синтаксис Bash (E-050.3, e2684be, 968f779).
- [x] Опубликовать ручной Ubuntu workflow диагностики нативных библиотек (E-050.3, a4ff0cb).
- [x] Подготовить отдельный Linux-упаковщик и проверку входных файлов. Прогнать локальные фикстуры (E-050.3).
- [x] Проверять ELF ABI и 16-КиБ PT_LOAD всех .so в APK, идентичность трёх Reflux .so и отсутствие прежнего APK после сбоя (E-050.3, локальные фикстуры).
- [ ] Проверить Linux Turnkey, реальный BuildCookRun и итоговый APK после готовности UE.
- [x] Подтвердить Linux NativeAOT и три Android ARM64 библиотеки с ABI, зависимостями, экспортами и 16-КиБ PT_LOAD (E-050.3, run 53136167251).
- [x] Проверить потоковые OCI writer и reader, зашифрованный индекс и восстановление ZIP64 по digest на локальном транспорте (E-050.4).
- [x] Подготовить приватный OCI-транспорт для локального ZIP и защиту BuildCookRun через Turnkey, проверить на фикстурах (E-050.4).
- [x] Подготовить и локально проверить защищённые фазы синтетического seed и скачивания ZIP для импорта (E-050.4).
- [x] Создать отдельный приватный пакет синтетическим seed и подтвердить отказ анонимному доступу ([run 53217590263](https://github.com/DeadFallen/reflux-player-64/actions/runs/53217590263)).
- [x] Подтвердить выключенное наследование и доступ только владельцу в Package settings для рабочего пакета (подтверждение владельца).
- [x] Заблокировать OCI PUT при неполном наборе Android ARM64 ASTC в скачанном ZIP. Проверить обычный ZIP, ZIP64 и отказ до записи на локальных фикстурах.
- [x] Проверить реальный закрытый импорт UE 5.8.4 на прошедшем ревизию SHA `a0aa69d` ([run 53278179956](https://github.com/DeadFallen/reflux-player-64/actions/runs/53278179956)).
- [x] Закрепить digest манифеста и SHA-256 ZIP из Summary в [lock](../ci/android-build.lock).
- [x] Подготовить и локально проверить отдельный ручной workflow холодного восстановления и Turnkey. Для прогона требуется [настройка окружения владельцем](./E050_ANDROID_CI.md#e-0504--холодное-восстановление-и-linux-turnkey).
- [ ] Проверить закрытый импорт, восстановление по digest и Linux Turnkey (E-050.4).
- [ ] Подтвердить упаковку Development ARM64 ASTC, проверку и подпись APK (E-050.5).
- [ ] Проверить два чистых запуска без обновления URL, сравнить APK и подтвердить автоматический триггер (E-050.6).
- [ ] Проверить возможность извлечения без хранения ZIP и пиковый расход упаковки APK при расчётном остатке 20,06 ГиБ по профилю dry-run.
- [x] Проверить применимость device authorization и refresh token по доступным материалам и зафиксировать блокер.
- [ ] Для альтернативы прямой загрузки подтвердить у Epic разрешённый способ автоматического получения Linux ZIP 5.8.4 в бесплатном CI.
- [ ] Для альтернативы прямой загрузки реализовать provider с тестами авторизации и ротации и проверить минимальный Range в ручном workflow после подтверждения канала.
- [x] Подтвердить наличие официального Linux Installed Build UE 5.8.4 с Android ARM64 Development/ASTC по метаданным архива (E-050.2); фактический импорт и запуск инструментов оставлены открытыми.
- [ ] Проверить preflight на реальном runner и зафиксировать доступные инструменты и свободное место.
- [ ] Добавить дешёвые проверки репозитория и packaging scripts: shell syntax, чистота артефактов, проверка обязательных файлов/настроек.
- [ ] Не пытаться собирать Unreal APK в GitHub Actions без лицензированной UE-среды и зафиксированного toolchain.
- [ ] Оценить CodeQL/Dependabot и NuGet vulnerability audit; не добавлять тяжёлые платные сервисы без необходимости.
- [ ] Сформировать правила форматирования C# и C++ и применять их постепенно, без массового переформатирования всего проекта.
- [ ] Проверять обновления CUE4Parse, Serilog, Newtonsoft.Json, BouncyCastle и прочих зависимостей по changelog/CVE и совместимости; обновлять небольшими группами.
- [ ] Добавить тесты на контракт пакета между Importer и Player.

Критерии готовности:
- Изменения Importer проходят воспроизводимые build/test checks.
- Изменения не ломают формат пакета.
- CI не тратит ресурсы на тяжёлую Android-сборку при каждом push.

## Этап 8. UX, релизная готовность и документация

**Приоритет: P3**

Задачи:
- [ ] Проверить доступность debug/dev меню в release build и исключить случайный запуск скрытых функций.
- [ ] Проверить прогресс импорта и запуска, отображение ошибок и доступность import.log.
- [ ] Проверить локализацию и мобильные подсказки; сначала определить фактическую целевую аудиторию.
- [ ] Написать CONTRIBUTING/developer guide: структура репозитория, версии toolchain, сборка, отладка, тесты, формат пакета.
- [ ] Добавить release checklist для Android ARM64: ABI, page-size compatibility, permissions, package signing, clean install/update, offline run.
- [ ] Зафиксировать известные ограничения GLES и подтверждённые устройства/драйверы.

Критерии готовности:
- Сборка воспроизводима по инструкции.
- Ошибки понятны пользователю и пригодны для диагностики.
- Документация соответствует реальному процессу сборки и тестирования.

## Приоритетный порядок выполнения

| Порядок | Этап | Приоритет | Зависимость |
|---:|---|---|---|
| 1 | Baseline и воспроизводимость | P0 | Нет |
| 2 | GLES совместимость и корректность | P0 | Baseline |
| 3 | Профиль рендеринга и frame pacing | P1 | GLES correctness |
| 4 | Память и текстуры | P1 | Baseline |
| 5 | Видео и Femme lifecycle | P1 | GLES correctness |
| 6 | CPU и Android lifecycle | P2 | Baseline |
| 7 | Importer pipeline | P2 | Независимый baseline Importer |
| 8 | Тесты, CI и зависимости | P2 | Инвентаризация |
| 9 | UX и release readiness | P3 | Стабильные основные сценарии |

## Первые конкретные задачи

1. Получить/собрать GLES performance baseline на целевом Android ARM64 устройстве: отдельные измерения в сцене без видео и при воспроизведении видео. Если готовой сборки нет — проверить локальную сборочную среду и подготовить инструкцию, не тратя Actions.
2. По исходникам определить доступные runtime profiling hooks и фактический порядок применения Android CVars.
3. Профилировать Android render settings, прежде всего ScreenPercentage, deferred shading, shadow passes и GPUScene upload; не менять параметры без измерений.
4. Отдельно проверить стоимость MediaTexture/video и сравнить сцены с видео/без видео.
5. После baseline выполнить одну первую оптимизацию с измерением до/после; затем закрепить результат тестом и документацией. Совместимость Femme/materials и память проверять как guardrails.

## Реестр результатов

Для каждой задачи вести запись в формате:
- ID и дата;
- commit до/после;
- проблема и сценарий воспроизведения;
- изменённые файлы;
- техническая причина;
- решение и альтернативы;
- проверки и фактические результаты;
- frame-time/memory before/after, если применимо;
- регрессии и остаточные риски;
- статус: planned / investigating / implemented / verified / blocked.

## Целевой GPU: Mali-G52 MC2

Все первые performance captures и оптимизации ориентировать на Mali-G52 MC2. Отдельно фиксировать renderer/vendor/version, EGL/GLES extensions, SoC, display/render resolution, thermal state и frame-time p50/p95/p99. Не включать Adreno-only video output path и не переносить Qualcomm workarounds. Mali guardrails и измерительный план приведены в [ANDROID_EGL_AUDIT.md](./ANDROID_EGL_AUDIT.md), раздел 7.

## Уточнение Android runtime конфигурации

В `Player/Config/Android/AndroidEngine.ini` уже заданы `r.ScreenPercentage=75`, shadow quality 3 и shadow maps 1024. Общие shadow values из `DefaultEngine.ini` нельзя трактовать как фактические Android значения без проверки config merge. `r.GPUScene.UploadEveryFrame=1` оставлен для исправления визуального дефекта; его стоимость не доказана. Подробности и исторический video timing — в [ANDROID_EGL_AUDIT.md](./ANDROID_EGL_AUDIT.md), записи E-006–E-008.

## Не входит в ближайший объём

- Переписывание Vulkan renderer или его оптимизация как отдельная цель.
- Замена системного драйвера Android.
- Слепое снижение качества графики ради цифры FPS.
- Массовое обновление зависимостей без анализа совместимости.
- Запуск дорогих Actions без готового набора изменений и понятной цели.

## 9. Проверенные performance hooks и следующий runtime шаг

**Дата:** 2026-12-31

Исходники подтверждают уже существующие мобильные механизмы PhoneRes / PhoneResTick и PhoneShadows. Их lifecycle уточнён:

- PhoneRes вызывается из UDGUI::ApplySettings(); PhoneResTick вызывается из UDGDirector::Tick().
- UDGDirector::IsTickable() возвращает bRunning, поэтому adaptive resolution обновляется только при активном director/gameplay сценарии, а не в меню и не после Stop().
- Новая установка пропускает прямой ApplySettings() в Initialize(), но Android ViewportResizedEvent callback может вызвать его после первого resize: SizedFor изначально 0. Runtime activation на чистой установке ещё не доказана.
- PhoneShadows вызывается из ApplySettings() и из UDGDirector::Layer() при переключении actor tags/освещения; это не per-frame hook.
- PhoneResTick() использует GPU frame cycles при доступности, иначе Dt * 1000 (frame duration). Эти измерения нельзя смешивать.
- При FrameRate == 2 включается VSync и снимается frame-rate limit, но adaptive resolution всё равно получает budget 60 FPS. Это проверить на дисплеях 90/120 Hz; не менять без capture.

**Ближайшие задачи P0:**
1. Снять cold-start capture на чистой установке и на сохранённых настройках; проверить момент применения ApplySettings() после viewport resize.
2. Зафиксировать r.ScreenPercentage, display refresh rate, VSync/frame cap, EGL/GLES renderer и frame-time p50/p95/p99.
3. Сравнить сцену с активным UDGDirector и меню; отдельно сравнить GPU timing и frame-duration fallback.
4. Получить stat unit, stat gpu, stat scenerendering, stat slate, stat rhi и CSV capture, если команды доступны в Android Development build. При отсутствии надёжного GPU timing использовать Perfetto/Android GPU Inspector.
5. Не менять ApplySettings() lifecycle, frame budget mapping, ScreenPercentage, shadows или r.GPUScene.UploadEveryFrame до получения baseline.

Подробные подтверждённые call sites и ограничения описаны в [ANDROID_EGL_AUDIT.md](./ANDROID_EGL_AUDIT.md), записи E-014–E-016. В этом проходе исходники не менялись; APK и Actions не запускались.

## 10. Existing Android profiling path: use before adding new instrumentation

Source audit found an existing frame sampler and report export. This moves the immediate next task from writing a new profiling panel to collecting reproducible captures.

### Current implementation
- DGCrumb.cpp samples frame delta and Game/Render/RHI/GPU cycle counters from OnEndFrame.
- A 10-second ticker writes `speed:` and `memory:` lines. Speed includes calculated FPS, slowest frame, share of frames over 40 ms, average Game/Render/RHI/GPU ms, ScreenPercentage and viewport size.
- Android test menu → PageLook → Report → Save a report now exports `Downloads/RefluxPlayer-report.txt`. The report includes device/OS info, current-run notes and Android logcat.
- Rolling Android log: `Android/data/com.refluxplayer.app/files/Logs/RefluxPlayer.log`; rotation keeps up to five prior runs.

### P0 capture procedure
1. Record renderer (GLES/Vulkan), Swappy setting, scene, device temperature/state and whether the scene is warmed up.
2. Keep the same scene and camera position; let it run for 20–30 seconds without opening the test menu.
3. At the end of the measurement window, use PageLook → Report → Save a report now. This call resets the current PerfSay accumulator, so do not trigger it mid-window.
4. Repeat three captures per workload. Keep menu/idle and active-scene workloads separate.
5. Preserve full `speed:`, `memory:`, `engine ready`, `drawing with` and EGL/GLES/Mali lines in the report/log.
6. Compare GLES and Vulkan in separate runs. Do not change ScreenPercentage, shadows or Swappy between baseline repetitions.

### Instrumentation gap / follow-up
- Current report contains average timings, slowest frame and percentage slower than 25 FPS, but no p50/p95/p99.
- GPU cycles are printed as `chip 0.0` if the RHI does not provide a usable value; the current output does not explicitly distinguish unavailable timing from a true zero.
- Test-menu Fps overlay is smoothed and should not be used as the primary measurement.
- Do not add a second sampler until actual reports show what is missing. First possible code change after baseline: make GPU timing availability explicit and add frame-time percentiles with bounded memory/low overhead.

See E-018 and E-019 in [ANDROID_EGL_AUDIT.md](./ANDROID_EGL_AUDIT.md).

## 11. First device capture: isolate video-to-texture before broad renderer changes

The first supplied Android report (Reflux Player 0.2.8, Xiaomi MT6768 / Mali-G52 MC2, Android 16) shows a stable menu baseline near 56–60 FPS, followed by a drop to 6–7 FPS after entering `match, level 1`. In the low-FPS window, average RHI time is about 126–155 ms and GPU timing about 46–50 ms; ScreenPercentage is already 80%. App memory is about 1.6–1.8 GB with roughly 2.4–2.6 GB system memory free in the corresponding samples. This does not look like system-wide RAM exhaustion.

The Android logcat captured during the low-FPS period also contains repeated H.264 MediaCodec decoder instances, 1920x1080 video, 24 FPS timestamps, repeated ElectraTextureSample GLES 3.2 / Mali-G52 context and SurfaceTexture/BufferQueue setup, and video queues with many pending frames. This is a strong correlation with the video-to-texture path, not proof that video alone causes the entire RHI/GPU stall. See E-020 in the audit.

### P0: controlled video isolation
1. Keep the same match level, camera position, graphics quality, renderer, Swappy setting and ScreenPercentage.
2. Capture a 20–30 second window with video playback active.
3. Capture the same workload with the relevant video/cutscene playback prevented or absent, without changing unrelated renderer settings.
4. Compare FPS, Game/Render/RHI/GPU averages, slowest frame, memory, MediaCodec instance churn and BufferQueue pending counts.
5. Repeat each case at least twice. Record whether the scene is in a cutscene, idle gameplay or active gameplay.

### P0: source audit targets
- Trace every runtime path that creates/opens a MediaTexture or Electra decoder in the match level.
- Check whether hidden or no-longer-visible video samples continue decoding.
- Check decoder and SurfaceTexture lifetime/reuse, duplicate starts, teardown ordering and pending frame backlog.
- Verify that video output is composited into the game texture without forcing avoidable GL context switches or synchronous waits on the render/RHI thread.

### P1: only after video isolation
Profile the scene's non-video RHI/GPU work: draw-call count, shadow passes, render-target bandwidth, material passes and GPU/CPU synchronization. Do not globally reduce shadows, HDR, shading path or ScreenPercentage until the video A/B result and a separate scene profile show which workload is responsible.

No source-code or runtime configuration changes are authorized by this capture alone. Keep the current GLES path and stability guardrails intact while collecting the A/B evidence.


## 12. Android native-resolution baseline (2026-12-31)

The user requested a 100% render-scale baseline. The previous configuration did not guarantee it: AndroidEngine.ini used 75%, ApplySettings() recalculated the scale from the selected resolution, and PhoneResTick() could then lower it to 80% of its ceiling during gameplay. The first device report consequently showed 100% in the menu and 80% after entering the match.

**Implemented in main:**
- AndroidEngine.ini now sets r.ScreenPercentage=100.
- Android ApplySettings() now passes 100% to SetResolutionScaleValueEx() and PhoneRes().
- Android PhoneResTick() no longer applies adaptive downscaling. The iOS adaptive path is unchanged.

This is a measurement-control change, not a performance optimization by itself. Expect potentially lower FPS at 100% than the former adaptive 80% state. The goal is to expose the true scene cost and then optimize the expensive path without trading away image resolution. No APK build or device runtime verification has been performed yet.

**Next steps:**
1. Verify the source diff and Android compile guards.
2. Continue tracing the match-level video asset/script call path and decoder teardown/reopen behavior.
3. Collect a new 100% report and compare it with the previous 80% capture. Keep scene, camera, quality, renderer and thermal state comparable.
4. Isolate video playback before changing shadow, HDR, deferred shading or GPUScene settings.


## 13. Femme media decoder lifetime audit

The source audit found that Femme has a dedicated two-slot media pipeline, separate from UDGScreen movies. ADGFemme creates two UMediaPlayer and two UMediaTexture instances. Standby() starts a looping standby film. When PlayFam() requests another film, Open() closes/reconfigures the back slot while the current front slot remains alive; Tick() waits until the new texture has at least two ready frames, swaps it to the material, detaches the old texture and closes the old player.

This two-player overlap is intentional gap-free switching. It can temporarily require two decoders, and a slow first frame can extend the overlap. Sequential MediaCodec IDs in logcat are not proof that all instances coexist. UI overlay movies created by UDGScreen::Movie() are a separate additional source of decoders.

**Next diagnostics:** correlate DGCrumb film shown-after timing with MediaCodec configure/release and BufferQueue events; identify the current Femme movie at the FPS drop; count overlapping decoders; compare standby-only, standby-to-action transition, and UI overlay movie cases. Do not remove the double-buffer path until evidence shows it causes the stall, because doing so risks black frames or visible gaps.

### Hidden Femme decoder follow-up

Source audit confirms that search/event code can hide the Femme actor without pausing or closing its current UMediaPlayer. ADGFemme::Tick() does not gate media processing on actor visibility. A hidden standby/action movie may therefore continue decoding while its plane is not rendered.

This is not a direct explanation for the supplied match capture because Match explicitly makes Femme visible. Treat it as a separate optimization candidate. Before changing lifecycle, compare 20–30 second hidden-vs-visible standby captures and verify that pause/resume preserves the double-buffer swap, looping and last-frame behavior.
## 14. Video lifecycle instrumentation for the next device capture

The first Femme swap and timeout diagnostics were capped at 3 and 8 events respectively, so later match transitions could be absent from the report. UI overlay movie players had no equivalent lifecycle notes.

Diagnostic instrumentation is now added:
- log every Femme movie open with slot/loop/wait mode;
- log every visible swap with time-to-first-visible-frame, texture dimensions and old slot state before close;
- log every no-picture timeout;
- log UI movie open and close events with image widget, loop mode, screen age and player state.

No media behavior or decoder policy changed. The next report should correlate these timestamped notes with Android MediaCodec configure/start/stop/release and BufferQueue events. Compare the exact match transition, not just the total number of codec IDs. Continue to keep Android render scale fixed at 100%.

## 15. UI media teardown fallback (2026-12-31)

Implemented a defensive cleanup at the UDGScreen lifecycle boundary: `NativeDestruct()` now calls `StopMovies()` before `Super::NativeDestruct()`. The normal `UDGUI::Close()` path already calls `StopMovies()`; the second call is harmless because the movie list has been reset. This covers direct UMG/Slate widget destruction paths that do not pass through the normal UI close helper.

This change is intentionally narrow. It does not change decoder overlap, movie open/reopen behavior, Femme double buffering, visibility policy, or rendering quality. It is not claimed as the root-cause fix for the match FPS collapse. Verify on device that UI movie open/close diagnostics pair correctly with MediaCodec release events. Source inspection only so far; no Unreal/APK build or runtime verification has been performed.

## 16. Explicit UI movie source replacement (2026-12-31)

Implemented explicit close-before-open for a reused `UDGScreen` movie image. `FDGMovie` now remembers its assigned file. When the same image is used to open another source, the current player state and source age are logged, the old `UMediaPlayer` source is closed, and only then is the new file opened. This is relevant to the title-to-door movie transition, which reuses the same image/player.

This change is limited to the UI movie path. Femme's separate double-buffered media path remains unchanged. It is a deterministic lifecycle/diagnostic improvement, not a confirmed root-cause fix for the match FPS collapse. Verify the replacement/close diagnostics against MediaCodec release/create events on device. No Unreal/APK build or runtime verification has been performed yet.

## 17. Femme hidden/visible playback correlation

The source call graph confirms that Search/event scripts hide and show Femme independently of media playback, while Match entry explicitly shows her. Do not pause or close hidden playback as a speculative FPS fix: the current two-slot design may intentionally predecode the next visible frame.

A transition-only diagnostic now records the first observed visibility state and subsequent changes, together with current/shown movie, pending swap and coarse front/back player states. This adds no per-frame logging and changes no playback behavior.

**Next device check:** compare the visibility records with Femme film open/shown events and MediaCodec lifecycle events. First establish whether a hidden actor retains an active decoder, whether the next visible state requires the already-decoded frame, and whether hidden playback overlaps with UI overlay movies. Only then consider a lifecycle optimization, with a visible-transition/black-frame regression check.
## 18. Reconstruct Femme decoder overlap from slot transitions

Per-slot `film: slot` state-transition records now complement visibility and open/shown records. Correlate slot state changes with Android MediaCodec lifecycle events to establish whether two decoders overlap during a handoff, how long the old slot remains active, and whether hidden playback persists.

Do not infer physical codec count from UMediaPlayer state alone. Validate against MediaCodec configure/start/stop/release and SurfaceTexture/BufferQueue records. If repeated long-lived overlap is confirmed, evaluate a narrowly scoped lifecycle change with visible-frame continuity and next-animation latency checks.

## 19. Remove redundant Femme transform submissions

**Status:** Implemented in source; runtime verification pending.

`ADGFemme::Pose()` now compares the desired actor location and plane scale with their current values before calling the corresponding setters. This avoids submitting unchanged transforms during stationary pose periods while preserving the existing animation and camera-relative pose calculations.

**Checks required:** Android build; verify stationary standby, animated slide, near-camera pose, movie handoff and transitions between pose states. Compare Game/Render/RHI timings in repeatable match captures. Do not claim a measurable FPS gain until the device A/B confirms it. This change does not address the separate high GPU/RHI workload or MediaCodec backlog.


## 20. First performance milestone: stable 24 FPS in gameplay

**Target:** Reach and sustain at least 24 FPS in the gameplay field on the target Mali-G52 MC2 device, without reducing the 100% render scale or sacrificing stability/visual correctness. The supplied report's gameplay window was approximately 6.1–6.9 FPS, so the first milestone is a substantial reduction in frame cost, not a cosmetic overlay change.

**Measurement gate:**
- Use the same match level, camera, gameplay state, renderer and quality settings.
- Warm the scene for 20–30 seconds, then capture three separate 30-second windows.
- Require average FPS >= 24 and p95 frame time <= 41.67 ms in each repeat; also record p99/max frame time, Game/Render/RHI/GPU times, MediaCodec lifecycle and BufferQueue backlog.
- Keep render scale pinned at 100%; record thermal state and device refresh rate.
- Do not interpret RHI time as pure GPU execution time or treat unavailable GPU timing as zero.

**Current narrow optimization:** E-030 caches Femme mouth material state/movie/frame and skips repeated dynamic material parameter writes when the movie frame has not advanced. This preserves media-clock-based lip-sync. It is a candidate optimization only; no FPS gain is claimed until device A/B capture confirms it.

**Next investigation priority:** establish whether the severe RHI/GPU stall is dominated by video texture upload/synchronization or non-video match rendering. Correlate Femme/UI movie lifecycle with MediaCodec and BufferQueue events, then profile draw calls, shadow/deferred/HDR/custom-depth passes separately. Do not lower resolution, shadows or HDR blindly.


### Follow-up after E-031: measure UI tick cost before changing cadence

Source review found that UDGScreen::NativeTick() calls UDGFitText::Fit() for every registered fitted text widget on each widget tick, and polls GetDuration()/GetTime() for every active non-looping UI movie. These are candidate Game Thread costs, not confirmed causes of the gameplay collapse. The next code change should be a bounded, low-overhead aggregate measurement of active Fit/movie counts and elapsed time, not an arbitrary polling-rate reduction. Preserve media callback timing and layout invalidation semantics. In parallel, continue identifying match-only render passes and scene features that can account for the much larger RHI/GPU frame cost. No render quality or resolution reduction is approved without an A/B measurement and visual correctness check.


### E-032 implementation: bounded UI tick timing

Added a low-frequency aggregate timer to UDGScreen::NativeTick() for the existing text-fit pass and non-looping UI movie end polling. It emits one ui-tick summary per approximately 10-second window, including average microseconds per valid Fit call, average microseconds per active media poll, and peak per-screen counts. No cadence, media callback, layout, or rendering behavior was changed. The instrumentation is intended to decide whether UI work deserves optimization; it is not itself an FPS optimization. Build and device capture are required before drawing conclusions. Compare its reported cost with the same window's Game/Render/RHI/GPU measurements.


### Visual-quality constraint for the 24 FPS milestone

The 24 FPS milestone is not allowed to be achieved by turning the game into a visibly degraded mode. Keep 100% render scale and the current deferred/HDR/CustomDepth/shadow baseline while identifying bottlenecks. Do not blanket-lower shadow quality/resolution, disable HDR, switch shading path, strip material features, reduce video/texture resolution, or thin effects without evidence and same-camera visual A/B review. Prioritize CPU-side redundant work, avoidable synchronization/resource churn, redundant passes and provably invisible work. The Femme double-buffer video handoff and event-driven Firefly effect are fidelity-sensitive; neither may be simplified or paused based only on theoretical cost. A candidate must pass both the performance gate and visual correctness review.


### E-034 source review: gameplay tick and render workload

Reviewed the per-frame `UDGDirector::Tick()` path, glass-number sway, `ADGBoard::Tick()`, `ADGFirefly::Tick()` and the existing Android/iOS spotlight shadow policy.

The director tick combines task scheduling, scene fades/overlays, glass sway, camera work and scene-specific updates. The board maintains its animated eye/halo, liquid and bubble effects during a match; the liquid integrator and bubble count are bounded. Firefly simulation and per-instance uploads occur around its event-driven lifetime and its instances do not cast shadows. These are candidates for targeted profiling, not evidence that any one of them explains the sustained gameplay frame cost.

The existing `PhoneShadows()` policy is applied on layer changes, not every frame. It retains more shadow-casting spotlights at higher quality tiers and disables static-mesh actor shadows only at the lowest tier. Do not change this policy as a blanket Mali fix: that would knowingly trade visual quality for performance before measuring the actual shadow-pass contribution.

**Next:** capture scoped match-subsystem timings and render-pass evidence on the target device, then correlate any spikes with Firefly activity and MediaCodec/BufferQueue events. Keep the 100% render scale, deferred/HDR/CustomDepth baseline and current visual effects unchanged. No source runtime change or FPS improvement is claimed by this review.


### E-035 implementation: cache steady-state wall glow parameter

`UDGDirector::WallGlow()` previously submitted the same wall material vector parameter every frame when the selection pulse was inactive, even though its multiplier remained 1. Added a last-applied multiplier cache and skipped identical steady-state writes. The half-second animated pulse still updates at the original cadence, and cache state is invalidated when the wall material list is discarded.

This is a narrow CPU/render-state submission cleanup with no intended image change. It does not address GPU shader cost or the large RHI/GPU values in the supplied report, and no FPS improvement is claimed before device measurement. Verify idle wall, pulse animation, pulse end, repeated selection cycles and material recreation. Build/device verification is pending.


### E-036 implementation: cache stable drunk post-process parameters

The camera tick previously called `SetScalarParameterValue()` for all nine `M_DG_Drunk` parameters on every frame. Added a per-director last-applied-value cache and skip identical writes. The cache is reset when the dynamic material instance is created. The existing interpolation and parameter values are unchanged; active fade/wave changes still propagate.

This is a CPU-side render-state submission cleanup only. It does not reduce the post-process shader/pass cost and is not expected to solve the measured RHI/GPU bottleneck by itself. Validate transitions and debug toggles, especially `DGFxOff=drunk`, before treating it as complete. Build and device A/B are pending.


### E-037 implementation: cache unchanged frost amount

The search frost material previously received the same `Amount` scalar every camera tick while the Walker position and resulting frost amount were unchanged. Added a last-applied scalar cache, invalidated on dynamic material creation. The amount calculation and `FrostWas` state update remain per tick, and moving across the frost boundary still applies every changed value. No shader, blendable, visual quality or gameplay behavior change is intended. Validate stationary and moving search states, transitions, and material recreation. Build/device verification is pending.


### E-038 implementation: cache stable Cel/fog material parameters

`UDGDirector::Camera()` previously rewrote six `M_DG_Cel` parameters on every tick for every tracked material. Added last-applied caching for Gain, Cel, FogH, FogHalf, FogDist and FogCol. The cache is invalidated when a tracked instance becomes invalid or the list is rebuilt; newly discovered instances therefore receive a complete parameter set. The two-second Gain fade and all fog/cel formulas remain unchanged. No shader, render-pass or visual-quality change is intended. Validate level fades, cel/fog toggles, all fog variants and material recreation. Build/device verification is pending.


### E-039 instrumentation: aggregate camera tick cost

Added a low-frequency `camera-tick` aggregate timing line around `UDGDirector::Camera()`: average microseconds per call, peak call milliseconds, call count and window duration, emitted about every ten seconds. It uses the existing `DGCrumb` logging path and does not change camera or post-process behavior. This measures Game Thread CPU wall time for the full camera function only, not GPU pass cost or RHI/codec waits. Build and device log verification are pending.


## E-040. Измерить перекрытие видеоплееров Femme

**Статус:** инструментирование добавлено, runtime-проверка ожидает Android-сборку и захват на устройстве.

- [x] Добавить агрегированную статистику состояний двух MediaPlayer без изменения playback lifecycle.
- [ ] Снять `media-tick` одновременно с `speed` и системными MediaCodec/BufferQueue логами в одном игровом прогоне.
- [ ] Сопоставить интервалы decoder overlap/pending с p95/p99 frame-time и RHI/GPU.
- [ ] Только при подтверждённой корреляции исследовать безопасное сокращение лишней работы декодера/передачи текстуры; не отключать видео и не снижать его качество.

**Ограничение:** `playing/preparing` slots — состояния UE MediaPlayer, а не доказанное число реально работающих аппаратных декодеров. Hidden percentage показывает только состояние актора, не доказывает, что скрытый видеокадр не нужен сценарию.


## E-041. Измерить стоимость Firefly эффекта

**Статус:** CPU/instance telemetry добавлена, runtime-проверка ожидает Android-сборку и capture.

- [x] Измерять CPU wall time симуляции и обновления ISM.
- [x] Записывать количество Flies/Trail/instances и активность генерации.
- [ ] Сопоставить `firefly-tick` с `speed` во время событийного эффекта и обычного игрового поля.
- [ ] Если подтверждён заметный CPU-вклад, отдельно проверить безопасные оптимизации без изменения плотности, размера, яркости, движения и внешнего вида.

**Важно:** эффект событийный; не считать его причиной постоянной просадки до получения синхронных измерений.


## E-042 — ADGSprite Tick workload telemetry

- [x] Проследить per-frame путь `ADGSprite::Tick()`: постоянный actor tick, clock update и условные ветви движения/масштаба/fade/facing/bob/animation.
- [x] Добавить ограниченную агрегированную телеметрию раз в ~10 секунд без изменения sprite behavior.
- [ ] Снять `sprite-tick` в обычном игровом поле и при активных анимациях/событиях.
- [ ] По доле статичных tick-вызовов решить, оправдано ли event-driven отключение Tick для покоящихся спрайтов.
- [ ] Перед отключением Tick проверить все места, где напрямую меняются публичные `Bob`, `bFaceCamera`, `bFaceFully`, а также все вызовы MoveTo/ScaleTo/Fade/Anim; обеспечить повторное включение без пропуска первого кадра.

**Безопасность:** текущий коммит только считает состояния. Не меняет Tick enablement, transforms, материалы, текстуры, анимацию, визуальные эффекты или render scale. Сборка и device capture пока не выполнялись.


## E-043 — Skip unchanged camera-facing sprite rotations

- [x] Сохранить исходные формулы camera-facing ориентации.
- [x] Перед `SetActorRotation()` сравнить текущий и целевой rotator с допуском 0.01 градуса.
- [ ] Проверить статичную камеру и движение камеры на устройстве.
- [ ] Проверить bFaceFully, Tilt, движение actor и переходы поиска.
- [ ] Сопоставить Game/Render/RHI timings и `sprite-tick` с baseline.

**Ограничения:** оптимизация убирает только повторные actor-transform submissions при неизменной ориентации. Она не снижает число draw calls, анимационные обновления, материал/текстурную нагрузку или качество изображения. Build/device verification pending.


### E-044 — Cache unchanged sprite tint

- [x] Add an effective RGBA last-applied cache in `ADGSprite::Look()`.
- [x] Invalidate on plane/material creation and material replacement in `Solid()` / `Effect()`.
- [x] Preserve per-frame writes while Fade changes opacity and preserve immediate Tint changes.
- [ ] Build Android ARM64 and check compiler compatibility.
- [ ] Device-check multi-plane sprites, Solid, Effect, Tint and Fade; compare visual output and Game/Render/RHI timings.

No rendering quality, textures, shaders, shadows, render scale or animation cadence were changed. Runtime benefit remains unmeasured.


### E-045 — Skip invisible glass-number transform submissions

- [x] Keep the sway phase advancing for every valid glass/number pair.
- [x] Skip location/rotation setters while the number actor is hidden.
- [x] Apply the current pose immediately when `GlassLook()` reveals the number, after scale is set.
- [ ] Build Android ARM64 and verify helper/API compatibility.
- [ ] Device-check hide/reveal, taken/removed glasses, event labels, hot scaling and repeated rounds.
- [ ] Compare visual output and Game/Render/RHI timings against the same match baseline.

No visual-quality or render-setting changes. Runtime benefit remains unmeasured.

### E-046 — Measure ADGBoard Tick CPU cost and hidden workload

- [x] Add aggregate `board-tick` CPU timing, average/peak duration and sample count.
- [x] Record hidden-call percentage, average active bubbles and board-part count.
- [x] Keep all board, eye, liquid, bubble, sound and visual behavior unchanged.
- [ ] Build Android ARM64 and verify compiler compatibility.
- [ ] Capture visible-match and hidden-state windows alongside `speed`.
- [ ] Validate board reveal, hide, flip, tilt, glow and shake transitions.
- [ ] Consider skipping only proven redundant hidden-state work if the measured cost is material.

**Safety:** This is diagnostic instrumentation, not a performance optimization. It does not change rendering quality, render scale, update cadence or gameplay behavior. Runtime cost and FPS impact remain unmeasured.
