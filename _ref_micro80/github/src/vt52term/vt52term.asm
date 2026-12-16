; ═══════════════════════════════════════════════════════════════════════
; Эмулятор терминала VT-52 для МИКРО-80/ЮТ-88 CP/M 2.2
; ═══════════════════════════════════════════════════════════════════════
; + Обратный порт с ЮТ-88
; + Оптимизация по размеру
; + Убран прямой переход (не через точку входа) в МОНИТОР
; todo Расширена поддержка VT-52 (из моего МОНИТОРА РК86)
; todo Поддержка РК-86 (для этого нужен позиционно независимый код)
; todo Отслеживание позиции курсора. Теперь не зависит от рабочих ячеек МОНИТОРа.
; Для МИКРО-80 (Стандартный МОНИТОР и М/80К) и ЮТ-88 (МОНИТОР-F)
; используется системная переменная EK_ADR = 0F75AH
; todo Эмуляция графических символов (использование +-! и т.п.)
; todo Исправлен порядок обработки контрольных символов (обрабатываются независимо от активной Esc- последовательности)
;
; Мнемоники: Intel 8080 (см. OPCODE_REFERENCE.md). Конвертация из Z80-синтаксиса:
;   LD r,nn->MVI r,nn; LD r,(HL)->MOV r,M; LD (HL),r->MOV M,r; LD (HL),imm->MVI M,nn;
;   LD HL/DE,nnnn->LXI H/D,nnnn; LD A,(addr)->LDA addr; LD (addr),A->STA addr;
;   INC/DEC r->INR/DCR r; OR A->ORA A; XOR A->XRA A; CP nn->CPI nn;
;   безуд. JP->JMP; условные JP Z/NZ/C/NC->JZ/JNZ/JC/JNC; PUSH/POP AF->PUSH/POP PSW;
;   RRCA->RRC (циклический сдвиг вправо с переносом); EX DE,HL->XCHG.
;
; Таблица поддерживаемых кодов (+ означает наличие поддержки)
;
; Code		Name					Meaning
; +A		Cursor up 				Move cursor one line upwards.
; 									Does not cause scrolling when it reaches the top.
; +B		Cursor down 			Move cursor one line downwards.
; +C		Cursor right 			Move cursor one column to the right.
; +D		Cursor left 			Move cursor one column to the left.
; F			Enter graphics mode		Use special graphics character set, VT52 and later.
; G			Exit graphics mode		Use normal US/UK character set
; +H		Cursor home 			Move cursor to the upper left corner.
; I			Reverse line feed 		Insert a line above the cursor, then move the cursor into it.
; 									May cause a reverse scroll if the cursor is on the first line.
; +J		Clear to end of screen 	Clear screen from cursor onwards.
; +K		Clear to end of line 	Clear line from cursor onwards.
; L			Insert line 			Insert a line.
; M			Delete line 			Remove line.
; +Yrc		Set cursor position		Move cursor to position c,r, encoded as single characters.
; 									The VT50H also added the "SO" command that worked identically,
; 									providing backward compatibility with the VT05.
; +Z			ident					Identify what the terminal is, see notes below.
; =			Alternate keypad		Changes the character codes returned by the keypad.
; >			Exit alternate keypad	Changes the character codes returned by the keypad.
;
; Таблица дополнительных поддерживаемых кодов
;
; +E	Clear screen			Clear whole screen GEMDOS/TOS extension

        CPU     8080

        INCLUDE cfg.inc
        INCLUDE syscalls.inc

        ORG     TERM_ADDR

        JMP     VT52_CO          ; 0 Печать символа на экран
        JMP     VT52_CI          ; 3 Ввод символа с клавиатуры
        JMP     VT52_CST         ; 6 Состояние клавиатуры
        JMP     VT52_MSG         ; 9 Печать ASCIIZ строки

VT52_CST:
        LDA     IDENT            ; LD A,(IDENT)
        ORA     A                ; OR A
        MVI     A,0              ; LD A,0
        RNZ                      ; RET NZ
        JMP     GetKeyboardStatus

VT52_CI:
        PUSH    H                ; PUSH HL
        LXI     H,IDENT          ; LD HL,IDENT
        MVI     A,1BH            ; LD A,1BH
        CMP     M                ; CP (HL)
        JZ      VT52_CI1         ; JP Z,VT52_CI1
        MVI     A,'/'            ; LD A,'/'
        CMP     M                ; CP (HL)
        JZ      VT52_CI2         ; JP Z,VT52_CI2
        MVI     A,'K'            ; LD A,'K'
        CMP     M                ; CP (HL)
        JZ      VT52_CI3         ; JP Z,VT52_CI3
        POP     H                ; POP HL

        PUSH    PSW              ; PUSH AF
Unpress:
        CALL    VT52_CST         ; Ждем отпускания
        INR     A                ; INC A
        JZ      Unpress          ; JP Z,Unpress
        POP     PSW              ; POP AF

        JMP     InputSymbol

;---------------------------------------------------------

VT52_CI1:
        MVI     M,'/'            ; LD (HL),'/'  (8080: MVI M,data)
        POP     H                ; POP HL
        RET
VT52_CI2:
        MVI     M,'K'            ; LD (HL),'K'  (8080: MVI M,data)
        POP     H                ; POP HL
        RET
VT52_CI3:
        MVI     M,0              ; LD (HL),0    (8080: MVI M,data)
        POP     H                ; POP HL
        RET

VT52_MSG:
        MOV     A,M              ; LD A,(HL)  — символ из строки по HL
        ANA     A                ; AND A — проверка на конец строки (NUL)
        RZ                       ; RET Z
        PUSH    B                ; PUSH BC
        MOV     C,A              ; LD C,A
        CALL    TERM_ADDR        ; CALL PrintCharFromC (адрес терминала)
        POP     B                ; POP BC
        INX     H                ; INC HL — переход к следующему символу строки
        JMP     VT52_MSG

; Данная переменная одинакова для МОНИТОР и M/80K
EK_ADR  EQU     0F75AH           ; Текущий адрес экрана в позиции курсора

VT52_CO:
        PUSH    H                ; PUSH HL
        PUSH    B                ; PUSH BC
        PUSH    D                ; PUSH DE
        PUSH    PSW              ; PUSH AF

        LDA     EscSequenceState ; LD A,(EscSequenceState)
        ORA     A                ; OR A (оригинал: OR A; CP 00h)
        JNZ     ProcessEscSequence ; JP NZ,ProcessEscSequence

        LXI     H,PrintCAndExit  ; LD HL,PrintCAndExit — адрес возврата из эмулятора
        PUSH    H                ; PUSH HL

        MOV     A,C              ; LD A,C
        CPI     ' '              ; CP ' '
        RNC                      ; RET NC (печатать символ)

        CPI     08h              ; CP 08h
        RZ                       ; RET Z
        CPI     0Ah              ; CP 0Ah
        RZ                       ; RET Z
        CPI     0Dh              ; CP 0Dh
        RZ                       ; RET Z
        CPI     1Fh              ; CP 1Fh
        RZ                       ; RET Z
        POP     H                ; POP HL
        CPI     1Bh              ; CP 1Bh
        JNZ     ExitTerm         ; JP NZ,ExitTerm
        MVI     A,01h            ; LD A,01h
        STA     EscSequenceState ; LD (EscSequenceState),A

ExitTerm:
        POP     PSW              ; POP AF
        POP     D                ; POP DE
        POP     B                ; POP BC
        POP     H                ; POP HL
        RET

ProcessEscSequence:
        LDA     EscSequenceState ; LD A,(EscSequenceState)
        CPI     01h              ; CP 01h
        JNZ     LF5B9            ; JP NZ,LF5B9
        LXI     D,EndEscSeqPrintCAndExit ; LD DE,EndEscSeqPrintCAndExit
        PUSH    D                ; PUSH DE
        MOV     A,C              ; LD A,C

        CPI     'A'              ; CP 'A' — Cursor up
        MVI     C,19h            ; LD C,19h
        RZ                       ; RET Z (-> EndEscSeqPrintCAndExit)

        CPI     'B'              ; CP 'B' — Cursor down
        MVI     C,1Ah            ; LD C,1Ah
        RZ                       ; RET Z

        CPI     'C'              ; CP 'C' — Cursor right
        MVI     C,18h            ; LD C,18h
        RZ                       ; RET Z

        CPI     'D'              ; CP 'D' — Cursor left
        MVI     C,08h            ; LD C,08h
        RZ                       ; RET Z

        CPI     'E'              ; CP 'E' — Clear Screen (расширение с Atari)
        MVI     C,1Fh            ; LD C,1Fh
        RZ                       ; RET Z

        CPI     'H'              ; CP 'H' — Cursor home
        MVI     C,0Ch            ; LD C,0Ch
        RZ                       ; RET Z
        POP     H                ; POP HL
        MOV     C,A              ; LD C,A — восстанавливаем C

        CPI     'J'              ; CP 'J' — Clear to end of screen
        JNZ     LF58A            ; JP NZ,LF58A
        LHLD    EK_ADR           ; LD HL,(EK_ADR)
        MVI     A,0F0h           ; LD A,0F0h
        MVI     B,' '            ; LD B,' '
LF581:  MOV     M,B              ; LD (HL),B
        INX     H                ; INC HL
        CMP     H                ; CP H
        JNZ     LF581            ; JP NZ,LF581
        JMP     ExitEscSequence

LF58A:  CPI     'K'              ; CP 'K' — Clear to end of line
        JNZ     ESC_Y            ; JP NZ,ESC_Y
        LHLD    EK_ADR           ; LD HL,(EK_ADR)
        MOV     A,L              ; LD A,L
        ANI     0C0h             ; AND 0C0h
        ADI     40h              ; ADD A,40h ('@')
        MVI     B,' '            ; LD B,' '
LF59A:  MOV     M,B              ; LD (HL),B
        INX     H                ; INC HL
        CMP     L                ; CP L
        JNZ     LF59A            ; JP NZ,LF59A
        JMP     ExitEscSequence

ESC_Y:  CPI     'Y'              ; CP 'Y' — Move cursor to position
        JNZ     ESC_Z            ; JP NZ,ESC_Z

        ; --- Гашение текущего курсора
        LHLD    EK_ADR           ; LD HL,(EK_ADR)
        LXI     D,-07FFH         ; LD DE,-07FFH
        DAD     D                ; ADD HL,DE
        MVI     M,00h            ; LD (HL),00h  (8080: MVI M,data — гашение курсора)
        ; -----
        MVI     A,02h            ; LD A,02h
        STA     EscSequenceState ; LD (EscSequenceState),A
        JMP     ExitTerm

ESC_Z:  CPI     'Z'              ; CP 'Z'
        JNZ     ESC_SL           ; JP NZ,ESC_SL
        MVI     A,1BH            ; LD A,1BH
        STA     IDENT            ; LD (IDENT),A
        JMP     ExitEscSequence

ESC_SL:
        CPI     '/'              ; CP '/'
        JZ      ExitEscSequence  ; JP Z,ExitEscSequence

EndEscSeqPrintCAndExit:
        XRA     A                ; XOR A
        STA     EscSequenceState ; LD (EscSequenceState),A

PrintCAndExit:
        CALL    PrintCharFromC   ; CALL PrintCharFromC
        JMP     ExitTerm

LF5B9:  MOV     A,C              ; LD A,C
        CPI     1Bh              ; CP 1Bh
        JNZ     LF5C9            ; JP NZ,LF5C9
        MVI     A,01h            ; LD A,01h
        STA     EscSequenceState ; LD (EscSequenceState),A
        MVI     C,1Fh            ; LD C,1Fh
        JMP     PrintCAndExit

LF5C9:  LDA     EscSequenceState ; LD A,(EscSequenceState)
        CPI     02h              ; CP 02h
        JNZ     LF5E0            ; JP NZ,LF5E0

        XRA     A                ; XOR A
        MOV     A,C              ; LD A,C
        SBI     20h              ; SBC A,20h (' ')
        STA     LF616            ; LD (LF616),A
        MVI     A,03h            ; LD A,03h
        STA     EscSequenceState ; LD (EscSequenceState),A
        JMP     ExitTerm

LF5E0:  XRA     A                ; XOR A
        MOV     A,C              ; LD A,C
        SBI     20h              ; SBC A,20h (' ')
        CPI     3Fh              ; CP 3Fh ('?')
        JC      LF5EB            ; JP C,LF5EB
        MVI     A,3Fh            ; LD A,3Fh ('?')
LF5EB:  MOV     L,A              ; LD L,A
        LDA     LF616            ; LD A,(LF616)
        RRC                      ; RRCA (циклический сдвиг вправо)
        RRC                      ; RRCA
        MOV     C,A              ; LD C,A
        ANI     0C0h             ; AND 0C0h
        ORA     L                ; OR L
        MOV     L,A              ; LD L,A
        MOV     A,C              ; LD A,C
        ANI     07h              ; AND 07h
        ORI     0E8h             ; OR 0E8h
        MOV     H,A              ; LD H,A

        ; --- Новая позиция курсора
        SHLD    EK_ADR           ; LD (EK_ADR),HL
        LXI     D,-07FFH         ; LD DE,-07FFH
        DAD     D                ; ADD HL,DE
        MVI     M,80h            ; LD (HL),80h  (8080: MVI M,data — установка курсора)

ExitEscSequence:
        XRA     A                ; XOR A
        STA     EscSequenceState ; LD (EscSequenceState),A
        JMP     ExitTerm

IDENT:          DB 00h
EscSequenceState:
                DB 00h
LF616:          DB 00h