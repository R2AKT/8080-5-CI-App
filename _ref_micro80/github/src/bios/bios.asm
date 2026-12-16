; ═══════════════════════════════════════════════════════════════════════
; МИКРО-80/ЮТ-88 CP/M 2.2 BIOS
; ═══════════════════════════════════════════════════════════════════════
; + Является обратным портом ЮТ-88 CP/M 2.2 BIOS на МИКРО-80
; + Восстановление меток по публикации в МПСиС и CP/M Alteration Guide
; + Проведена небольшая оптимизация по размеру
; + Формирование структур диска сделана через библиотеку DISKDEF из CP/M Alteration Guide
; + Сделана поддержка не 4 модулей памяти (как в ЮТ-88), а 8-ми (как в МИКРО-80)
; + Исправлено "запаздывание" отображения нажатых клавиш (баг в f803h M80/K)
; + Исправлено неверное количество зарезервированных дорожек
; todo В нижнем ОЗУ с DF00H только таблица переходов, а сам BIOS перенесен в верхнее ОЗУ на F000H
; + Поддержка принтера
; todo Поддержка автоповтора ввода на МИКРО-80 -> отказ от F803? Можно, для надежности, проверять
; наличие вектора F81B
; todo Поддержка перенаправления (IOByte)
; todo Фиксы косяков МОНИТОРов перенесены в эмулятор VT-52
; + BIOS исключен с диска, т.к. он оттуда никем и никогда не грузится, а место занимает.
; todo Совместить MON и BIOS? Можно, но таблица переходов должна быть в ОЗУ, т.к.
; некоторые программы патчат таблицу переходов (CP/NET, например)
;
; Мнемоники: Intel 8080 (см. OPCODE_REFERENCE.md). Конвертация из Z80-синтаксиса:
;   LD r,nn->MVI r,nn; LD r,r->MOV r,r; LD r,(HL)->MOV r,M; LD (HL),r->MOV M,r;
;   LD (HL),imm->MVI M,imm; LD HL/DE/BC/SP,nnnn->LXI H/D/B/SP,nnnn;
;   LD A,(addr)->LDA addr; LD (addr),A->STA addr; LD HL,(addr)->LHLD addr;
;   LD (addr),HL->SHLD addr; INC/DEC r->INR/DCR r; INC/DEC HL->INX/DCX H;
;   ADD HL,rr->DAD rr; EX DE,HL->XCHG; OR A->ORA A; XOR A->XRA A; CP nn->CPI nn;
;   SUB nn->SUI nn; безуд. JP->JMP; условные JP Z/NZ/C/NC->JZ/JNZ/JC/JNC;
;   PUSH/POP HL/DE/BC->PUSH/POP H/D/B; RLCA->RLC (циклический сдвиг влево с переносом);
;   DI/EI сохраняются (у 8080 есть DI=0F3h / EI=0FBh по OPCODE_REFERENCE.md).

        CPU     8080

        INCLUDE cfg.inc
        INCLUDE syscalls.inc
        INCLUDE vt52term.inc
        INCLUDE dskdef.mac

        ORG     BIOS_ADDR


        JMP     BOOT                    ;-3: Cold start routine
        JMP     WBOOT                   ; 0: Warm boot - reload command processor
        JMP     VT52_CST                ; 3: Console status
        JMP     VT52_CI                 ; 6: Console input
        JMP     VT52_CO                 ; 9: Console output
        JMP     ListCharFromC           ;12: Printer output
        JMP     TapeWriteByte           ;15: Paper tape punch output
        JMP     TapeReadByte            ;18: Paper tape reader input
        JMP     HOME                    ;21: Move disc head to track 0
        JMP     SELDSK                  ;24: Select disc drive
        JMP     SETTRK                  ;27: Set track number
        JMP     SETSEC                  ;30: Set sector number
        JMP     SETDMA                  ;33: Set DMA address
        JMP     READ                    ;36: Read a sector
        JMP     WRITE                   ;39: Write a sector
        MVI     A,0FFh                  ;42: Status of list device
        RET

;SECTRAN (function 16)
;
;Translate sector numbers to take account of skewing.
;
;On entry, BC=logical sector number (zero based) and
;DE=address of translation table. On exit, HL contains
;physical sector number. On a system with hardware skewing,
;this would normally ignore DE and return either BC or BC+1.

        if      0
        MVI     B,00h                   ;45: Sector translation for skewing
        XCHG                            ; EX DE,HL
        DAD     B                       ; ADD HL,BC
        MOV     A,M                     ; LD A,(HL)
        STA     SECTOR                  ; LD (SECTOR),A
        MOV     L,A                     ; LD L,A
        RET
        else
        XCHG                            ; EX DE,HL
        DAD     B                       ; ADD HL,BC
        MOV     L,M                     ; LD L,(HL)
        MVI     H,0                     ; LD H,0
        RET
        endif

        if      M80FIX=1
CONIN:
        CALL    CONST                   ; Нажато что-нибудь?
        ORA     A                       ; OR A
        JZ      CONIN                   ; Ждем, пока ченить не нажмут
Unpress:
        CALL    GetKeyboardStatus       ; Ждем отпускания
        INR     A                       ; INC A
        JZ      Unpress                 ; JP Z,Unpress
        PUSH    H                       ; PUSH HL
        LXI     H,LASTKEY               ; LD HL,LASTKEY
        LDA     LASTKEY                 ; LD A,(HL) — читаем из буфера
        MVI     M,0                     ; LD (HL),0 — обнуляем буфер
        POP     H                       ; POP HL
        RET

LASTKEY:        DB 0
CONST:
        LDA     LASTKEY                 ; LD A,(LASTKEY)
        ORA     A                       ; OR A
        MVI     A,0FFH                  ; LD A,0FFH
        RNZ                             ; RET NZ — если в LASTKEY уже есть символ, говорим, что нажато
        CALL    ReadKeyCode             ; Если нажато, читаем символ без ожидания в буфер
        INR     A                       ; INC A
        RZ                              ; RET Z — если ничего не нажато, выходим
        DCR     A                       ; DEC A
        STA     LASTKEY                 ; LD (LASTKEY),A
        MVI     A,0FFH                  ; Ставим статус, что нажато
        RET
        endif

        if      M80FIX=2
        endif


; WBOOT (п/п 1)
;
; Перезагружает командный процессор и BDOS.
; CCP и BDOS хранится на зарезервированных дорожках квазидиска.
;
; @todo: вообще, зачем грузить с квазидиска, если эти же данные есть на ROM-диске?
; Оттуда и грузим. Другой вопрос, что надо бы предусмотреть возможность замены
; BDOS и CPP.

WBOOT:  LXI     SP,0080h                ; LD SP,0080h
        MVI     C,00h                   ; LD C,00h
        CALL    SELDSK
        CALL    HOME
        MVI     B,(BIOS_ADDR-CCP_ADDR)/128 ; LD B,2Ch количество блоков (CPP+BDOS)
        MVI     C,00h                   ; дорожка
        MVI     D,01h                   ; сектор
        LXI     H,CCP_ADDR              ; LD HL,CCP_ADDR
LOAD1:  PUSH    B                       ; PUSH BC
        PUSH    D                       ; PUSH DE
        PUSH    H                       ; PUSH HL
        MOV     C,D                     ; LD C,D
        CALL    SETSEC
        POP     B                       ; POP BC
        PUSH    B                       ; PUSH BC
        CALL    SETDMA
        CALL    READ
        ORA     A                       ; OR A
        JNZ     WBOOT                   ; JP NZ,WBOOT
        POP     H                       ; POP HL
        LXI     D,0080h                 ; LD DE,0080h
        DAD     D                       ; ADD HL,DE
        POP     D                       ; POP DE
        POP     B                       ; POP BC
        DCR     B                       ; DEC B
        JZ      GOCPM                   ; JP Z,GOCPM
        INR     D                       ; INC D
        MOV     A,D                     ; LD A,D
        CPI     09h                     ; CP 09h — сектор превысил максимум?
        JC      LOAD1                   ; JP C,LOAD1
        MVI     D,01h                   ; сектор
        INR     C                       ; дорожка
        PUSH    B                       ; PUSH BC
        PUSH    D                       ; PUSH DE
        PUSH    H                       ; PUSH HL
        CALL    SETTRK
        POP     H                       ; POP HL
        POP     D                       ; POP DE
        POP     B                       ; POP BC
        JMP     LOAD1                   ; JP LOAD1

; BOOT (п/п 0)
;
; Холодная загрузка. Выполняется при первом запуске системы.

BOOT:   LXI     SP,0100h                ; LD SP,0100h

        if      M80FIX=1
; ───────────────────────────────────────────────────────────────────────
; Проверяем наличие Микро-80 (Монитор РК)
; В этом МОНИТОРе неправильно реализован автоповтор, что приводит
; к "залипанию" в программах со связкой F812H/F803H.
; ───────────────────────────────────────────────────────────────────────

        LDA     0FFD8H                  ; LD A,(0FFD8H) — проверяем наличие Микро-80 с М/80К
        CPI     038H                    ; CP 038H — буква 'm' от приветствия
        JNZ     NORMALF800              ; JP NZ,NORMALF800 — если нет, работаем как обычно

        LXI     D,CONST                 ; LD DE,CONST
        LXI     H,BIOS_ADDR+6+1         ; LD HL,BIOS_ADDR+6+1 — патчим CONST
        MOV     M,E                     ; LD (HL),E
        INX     H                       ; INC HL
        MOV     M,D                     ; LD (HL),D

        LXI     D,CONIN                 ; LD DE,CONIN
        LXI     H,BIOS_ADDR+9+1         ; LD HL,BIOS_ADDR+9+1 — патчим CONIN
        MOV     M,E                     ; LD (HL),E
        INX     H                       ; INC HL
        MOV     M,D                     ; LD (HL),D

NORMALF800:
        endif

        if      BIOS_HELLO
        LXI     H,HELLO                 ; LD HL,HELLO
        CALL    VT52_MSG                ; CALL VT52_MSG
        endif

BOOT1:  XRA     A                       ; XOR A
        STA     0004h                   ; LD (0004h),A

;The IOBYTE lives at address 3 (in the Zero Page) and should be changed using BDOS calls 7 and 8 (get/set IOBYTE). The value is bitmapped:
;
;     Bits      Bits 6,7    Bits 4,5    Bits 2,3    Bits 0,1
;     Device    LIST        PUNCH       READER      CONSOLE
;
;     Value
;       00      TTY:        TTY:        TTY:        TTY:
;       01      CRT:        PTP:        PTR:        CRT:
;       10      LPT:        UP1:        UR1:        BAT:
;       11      UL1:        UP2:        UR2:        UC1:
;
;    BAT = batch mode. Use the current Reader for console input, and the current List (printer) device as the console output.
;    CRT = Standard console (keyboard and terminal screen).
;    LPT = Standard line printer.
;    PTP = Standard paper tape punch.
;    PTR = Standard paper tape reader.
;    TTY = Teletype device, eg a serial port.
;    UC1 = User defined (ie implementation dependent) console device.
;    UL1 = User defined (ie implementation dependent) printer device.
;    UPn = User defined (ie implementation dependent) output device.
;    URn = User defined (ie implementation dependent) input device.
;
        MVI     A,10010101b             ; LD A,10010101b
        STA     0003h                   ; LD (0003h),A

GOCPM:  DI                              ; На некоторых машинах имеется но где тогда включать?
        LXI     H,BIOS_ADDR+3           ; LD HL,BIOS_ADDR+3
        SHLD    0001h                   ; LD (0001h),HL
        LXI     B,0080h                 ; LD BC,0080h
        CALL    SETDMA
        MVI     A,0C3h                  ; LD A,0C3h
        STA     0000h                   ; LD (0000h),A
        STA     0005h                   ; LD (0005h),A
        LXI     H,BDOS_ADDR+6           ; LD HL,BDOS_ADDR+6
        SHLD    0006h                   ; LD (0006h),HL
        LDA     0004h                   ; LD A,(0004h)
        MOV     C,A                     ; LD C,A
        JMP     CCP_ADDR                ; JP CCP_ADDR

; SELDSK (п/п 9)
;
; Выбор привода диска, указанного в регистре C (0=A:, 1=B: ...).
; Called with E=0 or 0FFFFh.
;
; If bit 0 of E is 0, then the disc is logged in as if new;
; if the format has to be determined from the boot sector,
; for example, this will be done.
;
; If bit 0 if E is 1, then the disc has been logged in before.
; The disc is not accessed; the DPH address (or zero) is
; returned immediately.
;
; SELDSK returns the address of a Disc Parameter Header in HL.
; The exact format of a DPH varies between CP/M versions; note
; that under CP/M 3, the DPH is in memory bank 0 and probably
; not visible to programs. If the disc could not be selected
; it returns HL=0.

SELDSK: LXI     H,0000h                 ; LD HL,0000h
        MOV     A,C                     ; LD A,C
        ORA     A                       ; OR A
        RNZ                             ; RET NZ
        LXI     H,dpbase                ; LD HL,dpbase
        RET

; HOME (п/п 8)
;
;Move the current drive to track 0.

HOME:   MVI     C,00h                   ; LD C,00h

; SETTRK (п/п 10)
;
; Set the track in BC - 0 based.
;

SETTRK:
        if 1
        MVI     A,40H                   ; LD A,40H
        ADD     C                       ; ADD A,C
        MVI     B,11111110b             ; LD B,11111110b
LOOP:   SUI     40H                     ; SUB 40H
        MOV     C,A                     ; LD C,A
        JC      EXLOOP                  ; JP C,EXLOOP
        MOV     A,B                     ; LD A,B
        RLC                             ; RLCA — циклический сдвиг влево с переносом
        MOV     B,A                     ; LD B,A
        MOV     A,C                     ; LD A,C
        JMP     LOOP                    ; JP LOOP
EXLOOP: MOV     A,B                     ; LD A,B
        STA     DSKN                    ; LD (DSKN),A
        else
        MVI     A,11111110b             ; LD A,11111110b (0FEh)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59 (A<40)
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,11111101b             ; LD A,11111101b (0FDh)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,11111011b             ; LD A,11111011b (0FBh)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,11110111b             ; LD A,11110111b (0F7h)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,11101111b             ; LD A,11101111b (0EFh)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,11011111b             ; LD A,11011111b (0DFh)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,10111111b             ; LD A,10111111b (0BFh)
        STA     DSKN                    ; LD (DSKN),A
        MOV     A,C                     ; LD A,C
        CPI     40h                     ; CP 40h
        JC      LDB59                   ; JP C,LDB59
        SUI     40h                     ; SUB 40h
        MOV     C,A                     ; LD C,A

        MVI     A,01111111b             ; LD A,01111111b (07Fh)
        STA     DSKN                    ; LD (DSKN),A
        endif
LDB59:  LXI     H,TRACK                 ; LD HL,TRACK
        MOV     M,C                     ; LD (HL),C
        RET

; SETSEC (п/п 11)
;
;Set the sector in BC. Under CP/M 1 and 2 a sector
;is 128 bytes. Under CP/M 3 the sector size is given
;in the Disk Parameter Block.
;
; TODO:
;There has been discussion in comp.os.cpm about whether
;the parameter to this function is a byte or a word.
;The conclusion (based on examining the BDOS source)
;was that it is a word.

SETSEC: LXI     H,SECTOR                ; LD HL,SECTOR
        MOV     M,C                     ; LD (HL),C
        RET

;SETDMA (п/п 12)
;
;The next disc operation will read its data from
;(or write its data to) the address given in BC.

SETDMA: MOV     L,C                     ; LD L,C
        MOV     H,B                     ; LD H,B
        SHLD    DMAAD                   ; LD (DMAAD),HL
        RET

;READ (п/п 13)
;
;Read the currently set track and sector at the
;current DMA address. Returns A=0 for OK, 1 for
;unrecoverable error, 0FFh if media changed.

READ:   CALL    COMAD
        LXI     H,0000h                 ; LD HL,0000h
        DAD     SP                      ; ADD HL,SP
        SHLD    OLDSP                   ; LD (OLDSP),HL
        LHLD    PHAD                    ; LD HL,(PHAD)
        SPHL                            ; LD SP,HL
        LHLD    DMAAD                   ; LD HL,(DMAAD)
        MVI     B,40h                   ; LD B,40h
        LDA     DSKN                    ; LD A,(DSKN)
        OUT     40h                     ; OUT (40h),A
RDSK:   POP     D                       ; POP DE
        MOV     M,E                     ; LD (HL),E
        INX     H                       ; INC HL
        MOV     M,D                     ; LD (HL),D
        INX     H                       ; INC HL
        DCR     B                       ; DEC B
        JNZ     RDSK                    ; JP NZ,RDSK
ENDI0:  MVI     A,0FFh                  ; LD A,0FFh
        OUT     40h                     ; OUT (40h),A
OLDSP   EQU     $+1
        LXI     SP,0                    ; LD SP,0 (placeholder OLDSP, заполняется ассемблером)
        XRA     A                       ; XOR A
        RET

;WRITE (п/п 14)
;
;Write the currently set track and sector. C contains a deblocking code:
;
;C=0 - Write can be deferred
;C=1 - Write must be immediate
;C=2 - Write can be deferred, no pre-read is necessary.
;
;Returns A=0 for OK, 1 for unrecoverable error, 2 if disc is readonly,
;0FFh if media changed.

WRITE:  CALL    COMAD
        DAD     D                       ; ADD HL,DE
        SHLD    PHAD                    ; LD (PHAD),HL
        LXI     H,0000h                 ; LD HL,0000h
        DAD     SP                      ; ADD HL,SP
        SHLD    OLDSP                   ; LD (OLDSP),HL
        LHLD    PHAD                    ; LD HL,(PHAD)
        SPHL                            ; LD SP,HL
        LHLD    DMAAD                   ; LD HL,(DMAAD)
        MVI     B,40h                   ; LD B,40h
        DAD     D                       ; ADD HL,DE
        DCX     H                       ; DEC HL
        LDA     DSKN                    ; LD A,(DSKN)
        OUT     40h                     ; OUT (40h),A
WDSK:   MOV     D,M                     ; LD D,(HL)
        DCX     H                       ; DEC HL
        MOV     E,M                     ; LD E,(HL)
        DCX     H                       ; DEC HL
        PUSH    D                       ; PUSH DE
        DCR     B                       ; DEC B
        JNZ     WDSK                    ; JP NZ,WDSK
        JMP     ENDI0                   ; JP ENDI0

        ; --- START PROC COMAD ---
COMAD:  LXI     H,0000h                 ; LD HL,0000h
        LXI     D,0400h                 ; LD DE,0400h
        LDA     TRACK                   ; LD A,(TRACK)
        ORA     A                       ; OR A
        JZ      LDBDA                   ; JP Z,LDBDA
LDBD5:  DAD     D                       ; ADD HL,DE
        DCR     A                       ; DEC A
        JNZ     LDBD5                   ; JP NZ,LDBD5
LDBDA:  LXI     D,0080h                 ; LD DE,0080h
        LDA     SECTOR                  ; LD A,(SECTOR)
LDBE0:  DCR     A                       ; DEC A
LDBE8:  SHLD    PHAD                    ; LD (PHAD),HL
        RZ                              ; RET Z
        DAD     D                       ; ADD HL,DE
        JMP     LDBE0                   ; JP LDBE0

DSKN:   DS      1
TRACK:  DS      1
SECTOR: DS      1
DMAAD:  DS      2
PHAD:   DS      2

;       Блок определения дисков в системе
;
;       dn      номер диска 0,1,...,n-1
;       fsc     номер первого сектора на дорожке (обычно 0 или 1)
;       lsc     номер последнего сектора на дорожке
;       skf     необязательный параметр "коэффициент сдвига" для преобразования номера сектора
;       bls     размер блока данных (1024,2048,...,16384)
;       dks     размер диска в блоках (word)
;       dir     число записей каталога (word)
;       cks     число контрольных записей каталога (определение факта смены диска)
;       ofs     число пропускаемых дорожек (word)
;       [0]     необязательный 0, который принудительно включает двухбайтные указатели блоков

; Для Микро-80 размер диска не 256кб, а до 512Кб. В итоге при размере блока 1024 используется двухбайтные
; указатели блоков (т.к. их 256 и больше на диске), что недопустимо. Поэтому надо увеличивать размер блока в два раза.
; Или использовать двухбайтовые номера блоков и так же править загрузчик (Сейчас он ожидает именно однобайтовые номера блоков).
; Конструктивно в Микро-80 диск формируется из блоков динамического ОЗУ по 64кб (тех же, что и базовая память),
; Так же могут быть включены блоки ПЗУ и статического ОЗУ.

        disks           DISKSN
;       diskdef         0, 1, 8, 1, 1024, (64-6)+64*3, 64, 32, 6 ; Нормально для ЮТ-88, но нет для Микро-80
        diskdef         0, DISK_0_FSC, DISK_0_LSC, DISK_0_SKF, 2048, (32-3)+32*7, 64, 32, DISK_0_OFS
        endef

        if              BIOS_HELLO
HELLO:
        DB              01fh, "*MikrO/80* CP/M 2.2", 0ah
        DB              "RECOMPILED IN 8080-5 CI PROJECT (C) R2AKT", 0ah, 0
        else
        DB              0eah    ; Это для того, чтобы буфер не удалялся из бинарника
        endif