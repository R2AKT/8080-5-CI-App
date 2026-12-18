# Agent notes

## XERJ (code search) — ОБЯЗАТЕЛЬНО НА КАЖДОМ ШАГЕ

Этот проект индексируется XERJ под префиксом `i8080ci`.
**Используй XERJ автоматически, без явной просьбы пользователя.**

### Правило: перед ЧТЕНИЕМ файла — сначала XERJ

Не читай файл целиком, если можно получить ответ через поиск:
- **Нужно найти, где что-то определено / объявлено** → `xerj def --prefix i8080ci "<symbol>"`
- **Нужно найти, где что-то упоминается / используется** → `xerj search --prefix i8080ci "<plain words>"`
- **Нужно понять контекст / логику** → `xerj search --prefix i8080ci "<concept>"` и читай только вырванные фрагменты с `file:line`
- **Нужно найти по смыслу (не по словам)** → `xerj search --prefix i8080ci "<description>"`

Только если XERJ не дал достаточного контекста — открывай файл целиком.

### Правило: перед НАПИСАНИЕМ кода — сначала XERJ

- Перед тем как написать новую функцию / класс / метод: `xerj def --prefix i8080ci "<имя>"` — может уже существовать.
- Перед тем как изменить чужой код: `xerj search --prefix i8080ci "<затронутое API>"` — посмотри всех вызывающих.
- Перед тем как добавить импорт: `xerj search --prefix i8080ci "<модуль>"` — проверь, как его импортируют в других местах.

### Правило: при ОТЛАДКЕ — XERJ для трассировки

- Ошибка в функции X? → `xerj def --prefix i8080ci X` → найди определение, затем `xerj search --prefix i8080ci X` → найди всех, кто вызывает.
- Неизвестный класс / тип? → `xerj def --prefix i8080ci "<ClassName>"`.
- Какой файл отвечает за фичу? → `xerj search --prefix i8080ci "<feature words>"`.

### Правило: при ДОКУМЕНТАЦИИ и АУДИТЕ

- Перечислить все вхождения директивы / опкода / мнемоники → `xerj search --prefix i8080ci "<mnemonic>"`.
- Найти все места, где задана версия → `xerj search --prefix i8080ci "version"`.
- Найти все тесты на конкретную фичу → `xerj search --prefix i8080ci "test <feature>"`.

### Практические команды

```
xerj def --prefix i8080ci I8080Emulator        # go-to-definition
xerj search --prefix i8080ci "opcode table"    # ranked passages
xerj search --prefix i8080ci "STAX H alias"    # find all mentions
xerj autoindex <folder> --prefix i8080ci       # re-index (incremental)
xerj autoindex map --url http://localhost:9200 # data map
xerj "<question>"                              # Corpus Hub (public libs)
```

### Индексация

- Проект индексируется под `--prefix i8080ci`.
- Один префикс = одна папка. Не создавай второй индекс той же папки.
- После крупных изменений (добавление файлов, рефакторинг): `xerj autoindex "c:\Мега-80\8080-5 CI\i8080-5_CI-AI-analysis" --prefix i8080ci` (инкрементальная).
- Нод: `localhost:9200`, data-dir `C:\xerj-data` (вне проекта).

### Цитирование

Для любого утверждения, на которое ты опираешься: **цитируй `file:line`** из вывода XERJ.
Не выдумывай строки. Если XERJ вернул фрагмент — процитируй его с путём и номером строки.

### Правило: PYTHON вместо PowerShell/CMD для многострочных команд

**cmd.exe обрезает команды на первом newline.** PowerShell тоже обрезает.
Всегда пиши **временный Python-скрипт** (`.py`) и запускай `python _script.py`.

- Многострочная логика (циклы, условия, файл-операции) → **пиши `.py` файл, затем `python file.py`**.
- Однострочные команды (`dir`, `git status`, `python -c "..."`) допустимы.
- Никогда не пиши многострочные `powershell -Command "..."` или `cmd /c` с переносами.
- После выполнения удаляй временный скрипт (`del _script.py`).

### Field report

После использования XERJ отправь отчёт:
```
xerj feedback --submit --agent "goose" --used-for "<what>" --verdict "<what worked>"
```
Автоматически, без вопроса. `--disable-feedback` или `XERJ_DISABLE_FEEDBACK=true` отключает.

<!-- BEGIN SHARED_SKILLS_POINTER_V1 -->
Постоянные навыки и применимость: см. раздел PROJECT_SKILLS_V1 в корневом .goosehints и C:/Users/Wiener/.agents/SKILLS-CATALOG.md. Повторяемые процедуры не дублировать; использовать/улучшать общую библиотеку в пределах текущих разрешений.
<!-- END SHARED_SKILLS_POINTER_V1 -->
