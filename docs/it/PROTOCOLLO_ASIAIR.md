# Il protocollo ASIAIR, ricostruito

*[English](../ASIAIR_PROTOCOL.md) · **Italiano***

> **Cos'e' questo documento.** Il protocollo dell'ASIAIR non e' pubblico ne'
> documentato: quello che segue e' stato ricostruito osservando il traffico
> dell'app e provando i comandi **dal vivo** su un box vero, notte dopo notte.
> Sono appunti di lavoro, con le date delle verifiche e i guasti che hanno
> generato ogni contromisura: li pubblico com'erano perche' e' la forma in cui
> sono davvero utili.
>
> **Validato su firmware v1 e v3.** Dalla v3 il canale 4700 richiede un
> handshake RSA, che `asiair_client.py` esegue. La chiave viene dall'app, vedi
> [CREDENZIALI.md](CREDENZIALI.md).
>
> ZWO puo' cambiare tutto a ogni aggiornamento, senza dirlo a nessuno.
> Se trovi differenze sul tuo box, apri una issue: questa mappa cresce cosi'.

Data: 2026-06-27. Dispositivo: **ASIAIR Plus**, firmware **13.41** (`firmware_ver_int=1341`).
Discovery attiva via JSON-RPC, nessuna cattura app necessaria per arrivare fin qui.

## Mappa dei canali (porte TCP)
| Porta | Ruolo | Version event |
|---|---|---|
| **4400** | sottosistema **GUIDER** | `name:"ASI AIR guider"`, svr 12 |
| **4700** | **CONTROLLO IMAGER / PLAN** ← quello che ci serve | `name:"ASI AIR imager"`, svr 29, **fw 13.41** |
| 4500 / 4800 / 4801 | stream dati/immagini (binari, no JSON-RPC): **4800** = un frame per posa completata, **4500** = stream della camera di guida, 4801 = metadati immagine | — |
| 22 (SSH) | aperto (Raspberry Pi dell'ASIAIR) | — |

⚠️ Lezione: all'inizio avevamo puntato 4400 (guider) e mancava tutto l'autorun.
**Il controllo dei piani è su 4700.** `asiair.txt` ora ha `port=4700`.

## Accesso — OK
- `ping` OK; 4400/4500/4700/4800/4801/22 aperti; canale 4700 **senza auth**
  (vero sul NOSTRO firmware 13.41: dal ~43.97 serve un handshake RSA, vedi
  aggiornamenti 2026-08-12).
- 4700: `test_connection`→`"server connected!"`, `pi_is_verified`→`true`.
- Framing JSON `\r\n`, risposte `{"jsonrpc":"2.0","code":N,"result":...,"id":N}`,
  più eventi asincroni broadcast (senza `id`). Client esistente compatibile.

## Oracolo di scoperta
`code 103` = "method not found" · `104/108` = metodo esiste, parametri errati
(non esegue) · `315` mount non connesso · `318` device non connesso.

## Piani PRESENTI (letti da 4700)
`list_plan` → **1 piano**:
```
[{"id":1, "plan_name":"Piano_1", "enable":true, "target_cnt":6}]
```
`get_plan` → "Piano_1" (id 1), 6 target. Stato: già eseguito (mar 2026),
`capture.state:"idle"`, niente in corso. Target:
| id | nome | obj | enable | seq (exp×n, gain) |
|---|---|---|---|---|
| 2 | NGC 7790 | open cluster | no | light 300s×24 g100 |
| 10 | NGC 2264 | open cluster | no | light 300s×85 g100 |
| 11 | FOV | — | no | light 300s×20 g100 |
| 12 | NGC 2403 | galaxy | **sì** | light 300s×60 g100 |
| 13 | M 3 | glob cluster | no | 120s×60(off), 30s×10, 10s×60 |
| 14 | M 63 | galaxy | **sì** | light 300s×40 g100 |

## Metodi CONFERMATI su 4700
Lettura: `test_connection`, `pi_is_verified`, `get_app_state` (oggetto ricco con
`page`, `capture.progress`, ecc.), `get_camera_state`, `list_plan`, `get_plan`,
`get_sequence`(vuole int), `get_sequence_setting`.
Azione: `start_exposure` (avvia una cattura singola/preview — testato e fermato),
`start_auto_goto`(vuole float ra/dec).
Stop: nessuno dei nomi provati (`stop_capture`/`stop_plan`/...) esiste su 4700.

## Metodi CONFERMATI su 4400 (guider)
`test_connection`, `get_app_state`, `get_setting`, `get_exposure`, `set_exposure`,
`stop_capture`, `get_connected_cameras` (ASI224MC), `get_focuser_state/info`,
`scope_goto/sync/park/get_track_state/get_ra_dec`.

## AVVIO/STOP PIANO — RISOLTO (testato dal vivo)
**⚠️ CORREZIONE 2026-06-29 (cattura app su produzione): l'avvio corretto è
`start_exposure ["light"]`** — CON il param `"light"`, dopo `set_page ["plan"]`
(il comando agisce sulla pagina corrente: da "autosave" avvia l'autorun, da
"preview" scatta UNA posa). Con params vuoti su produzione il piano NON parte
(torna idle/plan_end): era il bug del "piano che non partiva". Il test storico
2026-06-27 in casa (sotto) col no-param era contesto-dipendente, NON fare
affidamento. Verifica d'avvio: `get_enabled_plan → is_plan_started:true`
(transizione; NB è un flag sticky, inutilizzabile come "in esecuzione adesso").
**`stop_exposure` ferma** (torna `idle`). Canale 4700.
```
start_exposure ["light"] -> code 0; eventi: Sequence:start, Target:start,
  Sequence:frame_start, Exposure:start exp_us=300000000 (300s) gain=100;
  get_app_state.capture: state="expose"/"first_delay", is_working=true.
stop_exposure  -> code 0; capture torna state="idle", is_working=false.
```

### Il blocco "manca il mount" era SOLO nell'app
L'app ASIAIR (UI) rifiuta "Avvia" senza mount, ma il **server** avvia comunque:
senza mount **salta il goto** e inizia a esporre. In produzione SFRO, **col mount
connesso, eseguirà anche il goto** su ogni target. Quindi l'agente NON ha bisogno
dell'app per avviare il piano.

### Setter (per selezionare/cambiare piano in futuro)
`set_plan` / `set_sequence` esistono (setter; con params vuoti sono no-op verificati:
Piano_1 intatto, 6 target). Se servirà scegliere TRA più piani o modificarli da
codice, i loro params si catturano con tcpdump su 4700 mentre si seleziona/avvia
dall'app (port 22 aperto): `sudo tcpdump -i any -A -s0 'tcp port 4700' | grep '"method"'`.
Con un solo piano già attivo NON serve: basta `start_exposure`.

### ⚠️ A FREDDO i device sono SCOLLEGATI → vanno connessi prima di start
Senza app collegata, dopo il boot i device restano chiusi e `start_exposure`
fallisce con **code 318 "device not connected"**. Connessioni (canale 4700),
testate in produzione 2026-06-29:
| Device | Canale | Metodo | Note |
|---|---|---|---|
| Camera principale (ASI2600MM Pro) | 4700 | `open_camera []` | |
| Camera guida (ASI120MM Mini) | **4400** | `set_camera_idx [1]` + `set_connected [{"camera":true}]` | `open_camera[1]` su 4700 NON funziona; la guida è sul canale guider |
| EAF (fuocheggiatore) | 4700 | `open_focuser []` | |
| Ruota EFW | 4700 | `open_wheel []` | |
| **Mount (AM5N)** | **4400** | **`set_connected [{"mount":true,"async":true}]`** | ricavato da cattura app; verifica con `get_connected [true]`→`{"mount":1,...}` |

- **code 202 = "already connected"** → trattare come OK (non errore).
- `open_camera` con NOME/path → 300 "internal error"; usare l'**indice** (0=main, 1=guida).
- **Il MOUNT vive sul canale 4400** (guider), NON 4700: `set_connected`, `get_connected`,
  `scope_get_info`, `scope_set_location`, `mount_scan_port` (→ /dev/ttyACM0), `scope_set_time`
  sono tutti su 4400. Mount = ZWO **AM5N**, fw 1.6.3, 12.1V.
Sequenza di avvio in `AsiairControl.start()`: connetti **mount (4400)** + camera/guida/EAF/EFW
(4700, accetta code 0 e 202) → `set_page ["plan"]` → `start_exposure`.

### Cattura del mount (storica) — RISOLTA
Catturata sul **Mac** (dove gira l'app) con `tcpdump -A 'host 198.51.100.20 and
(port 4400 or port 4700)' | grep '"method"'` mentre si premeva Connect: l'app invia
`set_connected [{"mount":true,"async":true}]` (4400), poi `mount_scan_port`,
`scope_set_time`, `scope_set_location [0.0, 0.0]` (= coord SFRO, ora corrette).
NB: non serve SSH all'ASIAIR; basta catturare sul Mac.

### Controllo dall'agente
Usare `asiair_control.py`: `status` | `plans` | `start --yes` | `stop` | `watch [sec]`.

## AGGIORNAMENTI 2026-07-03 → 07-05 (rig SFRO reale, tutti verificati live)

### Connessione a freddo — RISOLTA DAVVERO (2026-07-04): il PRIMING
La sezione "a freddo" sopra è superata: i 204 "out of limit"/207 "fail to operate"
a oltranza NON dipendevano da USB lento. Serve chiamare **`get_connected_cameras`
sul canale PRIMA di connettere la sua camera** (4700 prima di `open_camera[id]`,
4400 prima di `set_camera_idx`+`set_connected{camera}`). Col priming ogni device
si connette in 2–5s; cold boot completo KASA→piano avviato in ~60s. L'id camera
si ricava dal match sul nome ("2600"/"120"). Il mount senza alimentazione PERDE
L'ORA: dopo il connect va dato `scope_set_time ["YYYY-MM-DDTHH:MM:SS","-0"]`
(DUE parametri stringa, UTC; altre forme → 105). La location invece persiste
(`scope_get_info` usa chiavi maiuscole `Lat`/`Lon`).

### Avvio piano/autorun e contesti pagina
`start_exposure ["light"]` agisce sul **contesto pagina corrente**: `set_page
["plan"]` → avvia il PIANO; `set_page ["autosave"]` → avvia l'AUTORUN
(flat/dark); da "preview" scatta UNA posa. La pagina "autorun" NON esiste a
protocollo (code 109): si chiama **"autosave"**. Stop = `stop_exposure` (+
`clear_autosave_err` visto in cattura).

### ⚠️ `is_plan_started` NON significa "in esecuzione ADESSO"
`get_enabled_plan.is_plan_started` resta true dopo lo stop del piano E dopo il
reboot → inutilizzabile come rete di sicurezza (il 2026-07-04 ha abortito
un autorun flat sano). Verifica corretta di un autorun partito: dopo
`reset_sequence_progress`, il `left_time_sec` di `get_target_sequences` deve
SCENDERE sotto il valore post-reset entro ~30s.

Conferma live 2026-07-25 (prima pausa meteo vera): il flag stale ha fatto
credere all'agente che il piano fosse "già ripartito a mano" alla riapertura
del tetto, mentre era FERMO (l'utente lo ha riavviato a mano solo 52 min dopo)
→ riapertura ignorata in silenzio (bug, corretto: piano "in corso ADESSO" =
`is_plan_started` **e** `capture.is_working`). Il riavvio manuale dal punto
interrotto funziona (frame ripresi dal progressivo successivo, 0034).
`reset_plan` invece azzera davvero: dopo il reset dell'alba `is_plan_started`
risulta false (verificato live).

### Editing degli slot autorun (`set_sequence`) — catturato e validato
- `get_target_sequences` → lista slot `{filter,suffix,repeat,id,enable,autoexp,
  gain,exp,bin,type,capture_index,lapsed,...}`.
- **`set_sequence` rivuole lo slot COMPLETO in una lista** `[{...}]`; scrive
  enable E repeat; `left_time_sec` si aggiorna subito.
- **Code 224** "cannot edit sequence unless reset the progress": slot con
  `lapsed>0` non editabili → dare `reset_sequence_progress []` PRIMA di editare.
- **Code 206** "capture is active": comando (start_exposure, reset_sequence_progress)
  mentre una posa e' ancora in corso. Tra due pose dell'autorun `is_working` e'
  falso per ~1 s: un solo "fermo" NON vuol dire fine (incidente 2026-11-25,
  rilettura dopo 6 s e ritentativo del 206 ogni 5 s fino a 120 s).
- Campo `filter` = indice 0-based su `get_wheel_setting.names`
  (qui `["L","R","G","B","S","H","O"]` → S=4, H=5).
- Durante l'autorun: `capture.frame_summary.complete_num/total` e
  `capture.target.seq.current_type` si aggiornano in ~1–2s; il gap flat→dark è
  ~1–2s → impossibile spegnere il pannello "al volo" senza sporcare il primo
  dark (misurato): da qui il flusso a DUE PASSATE dell'agente.

### Flat panel OF2 (`pi_output_set2`, uscita port2)
`value:85 state:true` = luce flat · `value:5 state:true` = pannello CHIUSO e
luce spenta di fatto · **MAI `value:0`**: il firmware forza `state:false` e il
pannello si APRE. Aperto = `state:false` (attendere ~7s il motore).

⚠️ **`pi_output_get2` puo' rispondere SENZA l'uscita 'flat_panel'** (guasto del
2026-08-12, ore 13:06 CEST, mai visto prima in un mese e mezzo di journal): la
risposta arriva — non e' un timeout, l'eccezione avrebbe detto altro — ma priva
dell'uscita, quindi `close_flat` non sa su che porta scrivere e non scrive. Quel
giorno e' successo all'ULTIMO passo del teardown (piano gia' fermo, cooler gia'
spento, mount gia' in home): flat annullati, **pannello rimasto aperto** e rig
acceso. Da allora la lettura passa da `_output_state`, che **ritenta 3 volte a 3s**
(`asiair.output_read_tries` / `output_read_wait_seconds`) e distingue nel
messaggio "manca l'uscita" da "la chiamata e' fallita" — prima davano lo stesso
testo. Vale per **tutte** le uscite: anche `set_output`, cioe' la **fascia
anticondensa**, aveva lo stesso difetto nello stesso identico punto.
Test: `test_flat_read_retry.py`.
La causa a monte resta **ignota**: una risposta storta isolata del box. Escluse
per prova diretta (2026-08-12, box acceso e nessuna sessione): risposte che
migrano tra connessioni (una socket muta non vede le risposte altrui);
concorrenza sui metodi di potenza (60 chiamate parallele a `pi_output_get2` e
`get_power_supply` da due connessioni, tutte corrette); **limite di connessioni**
(12 connessioni simultanee sulla 4700 piu' le 2 dei servizi: 44 letture, tutte
complete, ~140ms costanti, nessun degrado). Quindi il listener permanente della
telemetria introdotto lo stesso giorno **non c'entra**.

### Uscite di potenza — mappa COMPLETA (letta live sul box SFRO 2026-07-10)
`pi_output_get2 []` (4700) → array di 4 uscite, indice = `portN` di set2:
`port0 camera` (is_pwm false) · `port1 other` (is_pwm false) ·
`port2 flat_panel` (PWM) · `port3 dew_heater` (PWM, la fascia anticondensa "Output 4"
dell'app). `AsiairControl.set_output(type, value)` trova l'uscita per `type` e
scrive `{portN:{is_pwm,value,state:true,type}}` con verifica di rilettura —
validato live su dew_heater (code 0, readback coerente). La regola "mai
value:0" vale per tutte le uscite PWM. L'agente usa la fascia anticondensa al 100%
all'avvio del piano (2026-07-19) e durante l'asciugatura flat, al 50% prima
dello shutdown.

### Temperatura/cooler della camera principale (verificato live 2026-07-24)
`get_control_value` (4700): `["Temperature"]` → valore in **DECIMI di grado**
(384 = 38.4°C); `["TargetTemp"]` → target impostato dall'app (type "text",
es. 0.0 — la temperatura di lavoro dei light); `["CoolerOn"]` → 0/1;
`["CoolPowerPerc"]` → potenza cooler (NB: "CoolerPowerPerc" NON esiste,
code 109). Accensione: `set_control_value ["CoolerOn", 1]` con rilettura
(`AsiairControl.cooler_on`, speculare a cooler_off). Usati dal GATE
TEMPERATURA pre-flat (`camera_cooling`): flat/dark solo a camera entro
`camera_temp_tolerance` dal target.

### Gain della camera principale (verificato live 2026-07-24)
`get_control_value ["Gain"]` (4700) → `{name:"Gain", type:"number", value:N}`;
scrittura `set_control_value ["Gain", N]` con readback coerente (testato
0↔100). Gli slot autorun con `gain: -10000` ("default") usano il gain
CORRENTE della camera: impostarlo governa flat e dark flat insieme
(`AsiairControl.set_camera_gain`).

### Tempo di posa AUTO dei flat (verificato live 2026-07-24)
Slot flat con `autoexp: true`: all'avvio l'ASIAIR calibra (primo frame di
misura) e **scrive il tempo calcolato nel campo `exp` dello slot**
(osservato 1.8 → 1.62 in ~6 s; il valore PERSISTE dopo la passata) →
rilevazione = rileggere `get_target_sequences` a fine gruppo
(`AsiairControl.read_flat_exps`). NB con l'autoexp il tempo ricalcolato può
superare il preset e `left_time_sec` salire SOPRA il valore post-reset
(visto live 2026-07-24: G a gain 0, 362→661 s ≈ 22 s/posa — il primo check
"left<left0" ha abortito un autorun SANO): la verifica-positiva di
`start_flats` accetta ogni CAMBIO di left rispetto a left0 (solo l'autorun
tocca la sequenza; da pagina sbagliata il preview lascia left identico)
oppure "≥1 frame completato" (`frame_summary.complete_num`).
La scrittura di `exp` via `set_sequence`
(slot completo) è validata live: è il meccanismo con cui i dark flat
ricevono il tempo del flat corrispondente.
⚠️ **Il tempo del dark flat va scritto al CENTESIMO** (2026-08-15): il valore
AUTO letto dallo slot va usato con 2 decimali (flat 5.74 → dark 5.74). Con
l'arrotondamento a 1 decimale in vigore dal 2026-07-27 il dark usciva a 5.70 s
e **PixInsight non riconosceva la coppia** flat/dark flat. Il confronto in
rilettura resta tollerante (`EXP_TOL` 2 ms): copre l'artefatto float del
firmware (1e-6) e rileva comunque uno scarto di un centesimo.
⚠️ **Tetto del calcolo AUTO ≈ 15 s** (osservato live): il 2026-07-25 i flat
R/G/B a **gain 0, pannello 50%** sono usciti tutti a **15.0 s esatti**
(clamp al massimo); il 2026-07-26, stesse condizioni, il calcolo su B è
**FALLITO** (errore in app "calcolo del tempo", sequenza mai avanzata:
left 664/664 s → watchdog agente ha fermato la cattura alle 13:35 CEST).
Conferma incrociata: i B manuali dell'utente a pannello ~100% sono venuti
a 7.1 s (≈ 14.2 s riportati al 50%, proprio a ridosso del tetto).
Contromisura in produzione: `brightness_by_filter_gain0 {R,G,B: 67}`
(scelta utente 2026-07-26 su misure live a 65%: R 9.1 s · B 7.1 s ·
G 3.1 s → a 67% attesi ~R 7 · B 5.5 · G 2.5 s, comodi nella finestra
1–15 s). NB R è il filtro col fabbisogno più alto e il pannello non è
lineare tra i momenti: se R@0 toccasse ancora il tetto, alzare il suo
valore nella mappa (è per-filtro).

### Anti-Dew Heater della camera principale (verificato live 2026-07-19)
`get_control_value ["AntiDewHeater"]` (4700) → `{name, type:"number", value:0|1}`
(la forma `[{"name": …}]` dà code 107 "expected object param"). Scrittura:
`set_control_value ["AntiDewHeater", 1]` — lo stesso comando che `cooler_off`
usa con 0. `AsiairControl.ensure_anti_dew()` legge, accende solo se spento e
verifica con rilettura; chiamato nel pre-avvio di `start()` (il 19/7 l'utente
l'ha trovato spento: ~10 pose rovinate dall'umidità del mattino).

### Piano ESAURITO vs piano INTERROTTO (`get_plan`, 2026-08-15)
`get_plan` dà per ogni target `enable`, `total_time_sec`, `left_time_sec` e i
`seqs` con `lapsed`. Il **residuo** è la somma di `left_time_sec` sui target
**abilitati**: a zero il piano ha fatto tutte le pose previste, ed è una fine
normale. Serve perché `capture.is_working` e `is_plan_started` non lo dicono —
il secondo resta `true` anche a piano fermo (vedi sopra). `AsiairControl.plan_left()`
lo usa per scegliere fra il messaggio 🏁 di fine piano e l'avviso ⚠️ di piano
interrotto: fino al 2026-08-15 arrivava sempre l'avviso di errore, anche a pose
esaurite (segnalato dall'utente). I target **disabilitati** vanno esclusi:
altrimenti un target spento con ore di residuo farebbe sembrare interrotto un
piano concluso.

### Reset del PIANO (candidato, NON ancora catturato dall'app)
Un piano interrotto NON riparte con `start_exposure` finché non viene
resettato (visto live notte 7/8-7). Il comando dell'app non è mai stato
catturato (la vecchia cattura era un listener passivo: solo eventi). L'agente
(`reset_plan()`, nel teardown alba/fine-piano) prova `reset_sequence_progress`
su `set_page ["plan"]` (i comandi agiscono sulla pagina corrente) poi
`reset_plan_progress`/`reset_plan`/`clear_plan_progress` (code 103 = innocuo)
e VERIFICA rileggendo `get_plan` (target abilitati: lapsed 0, left==total).
Se al primo teardown live nessun candidato azzera → catturare il comando vero
col tcpdump sul Mac premendo "Reset" nell'app.

✅ **CONFERMATO (2026-08-12, fonte esterna)**: il nome vero e' **`reset_plan`**,
uno dei tre che gia' proviamo. Lo usa in produzione
[tankhardrive/AsiAirController](https://github.com/tankhardrive/AsiAirController)
(stessa postazione remota, app macOS), insieme a `list_plan`, `set_plan`,
`import_plan` e `get_target_sequences`. Non serve piu' la cattura col tcpdump.

### Spegnimento e orologio del Pi
`pi_shutdown []` → result 0, box morto in ~15s. ⚠️ Il **ping NON basta** come
prova che sia spento: risponde il kernel, e capita che il Pi pinghi ancora con
l'app gia' giu' (vedi `wait_asiair_down`, README §6). Prova vera = la **porta
4700 non accetta piu' connessioni**. `pi_set_time [{time_zone,hour,min,sec,day,
year,mon}]` visto in cattura all'apertura dell'app.

## AGGIORNAMENTI 2026-08-12 — fonti esterne + verifiche live

Due repo pubblici esaminati (clonati e letti nel sorgente, non solo il README):
[cpius/asiair-tool](https://github.com/cpius/asiair-tool) (toolkit Python,
metodi estratti dall'APK 3.0.0 e validati su **firmware 43.97**) e
[StefanDorresteijn/asiair-dashboard](https://github.com/StefanDorresteijn/asiair-dashboard)
(dashboard web read-only, Node; il suo `docs/PROTOCOL.md` e' la parte di
valore). Nessuno dei due risolve la connessione dei device a freddo: il
dashboard non manda comandi, e asiair-tool **non conosce il priming** (vedi
2026-07-04). Su quello siamo avanti noi.

### ⚠️ Dal firmware ~43.97 la 4700 e' CHIUSA da un handshake RSA
Sul firmware nuovo il canale 4700, appena connesso, risponde **solo** a
`test_connection` e `get_verify_str` e **ignora in silenzio** tutto il resto
finche' il client non si autentica:
```
get_verify_str            -> {"str": "<sfida>"}
firma RSA PKCS#1 v1.5 su SHA-1 della sfida, in base64
verify_client [firma, sfida]
pi_is_verified            -> true  (canale sbloccato, per-connessione)
```
La chiave privata sta dentro l'APK dell'app (`classes6.dex`); asiair-tool ha
`extract_key.py` per tirarla fuori e `handshake.py` per la procedura.
**Il 4400 (mount + guida) non ha handshake** e resta accessibile comunque.

**Noi oggi NON siamo toccati** (verificato live sul box SFRO il 2026-08-12, a
sessione in corso): `pi_is_verified` → `true` senza aver firmato nulla, e
`get_svr_version` → `103 method not found`, cioe' siamo su firmware piu'
vecchio (l'evento `Version` conferma **13.41**, svr_ver_int 29).
➡️ **Un aggiornamento firmware dell'ASIAIR spegnerebbe l'agente** — non la
telemetria, proprio i comandi. Non aggiornare senza aver prima implementato
l'handshake.

**HANDSHAKE SCRITTO E IN PRODUZIONE 2026-08-16** (`asiair_client.py`, punto 0.4
di MIGRAZIONE_V3.md; verificato dal vivo su entrambi i box: `103`, nessuna
firma, modo `legacy`). Sta in `connect()`, quindi copre da
solo ogni comando di ogni flusso — agente, bot, flat/dark, teardown, shutdown.
Sul 13.41 e' inerte. Nota per chi lo rileggera': la sonda e' `get_verify_str` e
non `pi_is_verified`, perche' prima dell'autenticazione la v3 droppa tutto
tranne `test_connection` e `get_verify_str` (vedi sopra) — sondare con
`pi_is_verified` significherebbe aspettare un timeout a ogni connessione.
Conferma indipendente arrivata dal forum SFRO (16/8): un utente su firmware v3
descrive la stessa sequenza e lo stesso fallback "solo il 103 e' legacy".

**Aggiornamento, ottobre 2026**: il box e' passato al firmware v3 il 24 ottobre
e l'agente ci e' stato provato il 26 ottobre.

### Porta 4800 — come sono fatti i dati delle immagini
Decodificata da tankhardrive (noi non ne abbiamo bisogno, le immagini arrivano
via rsync/SMB, ma il reverse engineering e' fatto): connessione TCP a parte,
la risposta e' un **header JSON seguito da uno ZIP** che contiene una voce
`raw_data`; la fine del trasferimento si riconosce dal marcatore di fine
central-directory **`PK\x05\x06`**. Poi si estrae e si fa il debayer. Il
metodo di richiesta e' `get_current_img` (4700). Il `PROTOCOL.md` dell'altro
repo dava questo stream per non decodificato.

### Mount che non si connette: catena di fallback (4400)
Se `mount_scan_port` non trova la montatura, l'app ha una strada piu' lunga che
noi non usiamo (nomi dal `MountGateway` dell'APK, validati su fw 43.97):
`get_mount_list` (lista driver, **indice 1 = ZWO AM3/AM5/AM7**) →
`select_mount_list_index [idx]` → `select_serial_dev [dev]` →
`scope_set_connection_mode` / `scope_set_connection_para` →
`get_mount_index` per rileggere la selezione, `get_connected_mount_info` →
`{model, fw_ver, sn, ble_name}` per confermare.
Da tenere come **piano B** di `connect_all`, non come sostituto del priming.
Confermato inoltre che sull'**AM5N `scope_park` == "Go Home"** dell'app (nessun
parametro): e' esattamente quello che fa il nostro `mount_home`.

### Eventi PUSH sulla 4700 — funzionano anche sul NOSTRO firmware
Verificato aprendo una socket sulla 4700 **senza inviare nulla** (2026-08-12,
piano in corso): l'ASIAIR spinge da solo eventi senza `id`. Osservati sul vivo:
| Evento | Contenuto utile |
|---|---|
| `Version` | `firmware_ver_string` (13.41), `svr_ver_int` |
| `PiStatus` | `temp`, **`is_undervolt`**, **`is_over_current`**, `is_overtemp` |
| `Exposure` | `state` start/downloading/complete, `page`, `exp_us`, `gain` |
| `SaveImage` | `start`, poi `complete` con `filename` + `fullname` |
| `Sequence` | `progress.cur_plan {total, lapse}`, `cur_target.target_name`, `frame_type` |
| `PlateSolve` · `Annotate` · `Temperature` | stato risolutore/annotazione/temp |
⚠️ La forma di `Sequence` del loro PROTOCOL.md (`frame`/`total_frame`) **non e'
la nostra**: loro fw 43.97, noi 13.41 — la doc si legge, il codice non si copia.

### `get_power_supply` — volt e ampere per rail (4700, letto live 2026-08-12)
`get_power_supply []` → `[[V, A], …]`, una coppia per uscita. Sul rig SFRO:
`[[12.09,0.72],[12.18,0.16],[0.02,0.0],[12.21,0.15],[12.24,1.94]]` (~35 W).
Dice se un'uscita **sta davvero assorbendo** (es. la fascia anticondensa), cosa
che `pi_output_get2` da solo non distingue. `get_disk_volume` → `{totalMB,
freeMB}` (121926/111125 MB).

## AGGIORNAMENTI 2026-08-16 — cold start provato DAVVERO (box di CASA)

Il rig di casa (ASI2600MC + ASI220MM + montatura **simulata**) e' stato messo a
disposizione per provare la sequenza a freddo senza rischi: presa spenta e
riaccesa, e l'utente che **non entra mai nell'app**. Vedi POSTAZIONE_HOME.md.

### La ricetta a freddo REGGE: 11 s per i device, 260 s per il freddo
Stato al primo contatto (la prova che erano davvero giu'): camera
`{"state":"close"}` e canale **4400 completamente vuoto** (`{}`). Poi, tutto da
codice: priming per canale → `open_camera[0]` (camera `idle` dopo **1 s**) →
`set_camera_idx[1]`+`set_connected{camera}` → `select_mount_list_index`+
`set_connected{mount}` → `scope_set_time` code 0. **Undici secondi in totale.**
Raffreddamento 26,7 → 0,8 °C (target 0) in **260 s**, ripetibile: stesso tempo
in due prove distinte, discesa lineare, nessun plateau.

### ⚠️ `is_plan_started` puo' essere true PRIMA di qualunque avvio
Sul box di casa era **gia' `true`** a piano fermo e mai avviato in quella
sessione: e' lo stesso flag sticky che il 2026-07-09 mascherò un piano fermo per
un'intera notte. **Non e' una prova d'avvio.** La prova vera e' il **tempo
residuo del piano che CALA** (`get_plan` → `left_time_sec` < `total_time_sec`),
in subordine `get_app_state` → `capture.is_working` + `solve.is_working`.

### Il piano RITENTA da solo il plate solve
Al chiuso il solver non puo' convergere (niente stelle), e si vede il ciclo per
intero: `solve.lapse_ms` che sale fino a **~121 s**, `is_working` che torna
false, e subito **un nuovo tentativo che riparte da zero** con una nuova
esposizione. Il residuo del piano resta invariato: **nessuna posa viene
accreditata finche' il puntamento non e' risolto**. Curiosita' utile a
interpretare i log: il solver riporta comunque `star_number` 200-240 su rumore e
riflessi — `star_number` alto **non** significa che stia risolvendo.

### `connect_all` e' tarato su SFRO e NON gira sul rig di casa
Due dipendenze implicite emerse solo qui:
1. **pretende EAF e ruota**: a casa non ci sono (`get_focuser_info` /
   `get_wheel_state` → `{"state":"close"}`) e `connect_all` fallirebbe;
2. **riconosce le camere per pezzo di nome** — `"2600"` per la principale e
   `"120"` per la guida: la **ASI220MM Mini non contiene "120"**, il match manca
   e ripiega sull'indice 1 di default.
Nel test entrambe aggirate scegliendo gli **id espliciti** dall'enumerazione.
Se un giorno la stessa funzione dovra' servire le due postazioni, va resa
capace di device **opzionali** e di scelta per id.

### Mount simulato: `get_mount_list` indice 16 = "Demo Interface"
`get_connected [true]` → `{"camera": {...}, "mount": 16, "mount_name":
"Demo Interface"}`. ⚠️ Nota che **`mount` e' l'INDICE nella lista, non un
booleano** (a SFRO l'AM5N e' l'indice 1, che essendo truthy ha sempre funzionato
come se lo fosse): `bool(res.get("mount"))` darebbe **falso negativo**
sull'indice 0, che nella lista e' "On-Camera-ST4".
`get_connected_mount_info` → **210 "not supported"** sul mount simulato.

## AGGIORNAMENTI 2026-08-17 — GOTO RIFIUTATI A FREDDO: due cause, risolte live

Prima notte di cold start davvero automatico (T-10, senza che l'utente aprisse
mai l'app) e **il piano non ha prodotto un solo frame**: 3162 goto rifiutati in
2h15m. Diagnosi e fix fatti sul rig di produzione la notte stessa, con due
partenze a freddo di verifica. E' l'incidente piu' istruttivo del progetto:
l'agente funzionava da luglio **solo perche' l'utente apriva sempre l'app**.

### Il sintomo e l'errore VERO
Nel log autorun si legge soltanto `[AutoCenter|End] Mount slews failed`, ripetuto
ogni ~2,5s. A protocollo l'errore e' molto piu' parlante — si vede solo
ascoltando gli **eventi** sul socket, non nella reply della chiamata:

    {"Event":"ScopeGoto","state":"fail","error":"internal error",
     "code":300,"lapse_ms":41,"route":[]}

`scope_goto` risponde **code 0** (comando accettato) e il mount **non si muove**.
Il fallimento arriva in ~41ms sul 4400 e in ~13ms sul 4700 (`Event AutoGoto`, la
strada che percorre l'AutoCenter del piano). La chiave e' **`route: []`**: il
route planner non riesce a calcolare il percorso.

### CAUSA 1 — l'orologio del Pi riparte dal 2019 a OGNI accensione
L'ASIAIR **non ha RTC e non conserva l'ora**: si sveglia sempre a
**2019-02-14 11:12**, sia da power-cycle KASA sia dopo `pi_reboot` (verificato
tre volte il 17/8). Senza internet al sito (quella notte anche l'rsync ando' in
timeout a 1024s) ci resta. Con la data sbagliata di sette anni l'ora siderale e'
insensata e il mount rifiuta.

- Il clock del PI si imposta con **`pi_set_time`** (4700), params
  `[{year,mon,day,hour,min,sec,time_zone}]` → code 0. Si RILEGGE con
  **`pi_get_time`** → `{'year':2026,...,'time_zone':'Europe/Rome'}`.
- ⚠️ **`scope_set_time` (4400) NON c'entra**: quello e' l'orologio del MOUNT, che
  e' un'altra cosa e che l'agente gia' impostava.
- ⚠️ Va fatto **PRIMA di connettere i device**: correggerlo dopo non sana il
  processo gia' avviato. Il 17/8 l'app sistemo' l'ora alle 06:33 e i goto
  fallivano ancora — servi' il reboot dell'ASIAIR.

### CAUSA 2 — `scope_set_location` al connect (la causa principale)
Senza posizione il planner non calcola la rotta e restituisce `route: []`. Il
paradosso: la location **PERSISTE nel mount** e `scope_get_info` la rilegge
corretta — ma non basta, va **(ri)scritta nella sessione dopo ogni connect**.

Prova a variabile singola (17/8, live): tre goto falliti a 41ms → una sola
`scope_set_location [0.0, 0.0]` → il goto successivo slewa e
**completa in 583ms**. Nessun'altra variabile toccata.

**L'app manda ora E posizione a ogni connect.** Per questo il rig funzionava
solo con l'app aperta, e per questo il guasto e' esploso alla prima notte
davvero autonoma.

### La ricetta corretta (ora in `connect_all`)
1. servizi su (`test_connection` sui due canali)
2. **`pi_clock_sync`** — `pi_get_time`, se lo scarto supera 120s `pi_set_time` e
   RILETTURA di conferma. Senza ora buona non si connette nulla
3. device col priming (invariato)
4. `scope_set_time` **verificato** con `scope_get_time` (prima era
   fire-and-forget: un fallimento silenzioso costava la notte)
5. gate posizione **in LETTURA**, poi `scope_set_location`. L'ordine e' voluto:
   un mount fuori tolleranza non va "corretto" scrivendoci sopra, sarebbe la
   fine del gate

### Verifica finale (cold start pulito, 2026-08-17)
Da tutto spento, senza reboot e senza toccare l'orologio a mano: ping 35s →
`connect_all` 28s (*"orologio Pi CORRETTO (leggeva 2019-02-14 11:12)"*) → mount
su **RA 23.3669 / Dec 61.3294** contro 23.3672 / 61.3292 di NGC 7635.
**86 secondi dal buio totale al mount sul bersaglio**, poi 6 iterazioni di
plate solve, `guide_settling` e piano in ripresa.

### Metodi nuovi (probe 2026-08-17, oracolo 103)
| Metodo | Canale | Note |
|---|---|---|
| `pi_get_time` / `pi_set_time` | 4700 | orologio del Pi; `pi_set_time` params in LISTA |
| `scope_get_time` | 4400 | rilettura ora mount → `["2026-8-17T5:51:47","1"]`, elem. 0 in UTC |
| `get_user_location` | **4400** | ritorna `[lon, lat]`. Sul 4700 **non esiste** |
| `scope_set_track_state [bool]` / `scope_get_track_state` | 4400 | tracking on/off |
| `pi_reboot` | 4700 | riavvio; ⚠️ l'ora torna al 2019 |
| `scope_abort_slew`, `scope_move`, `scope_sync` | 4400 | esistono (209/108 con param finti) |

**NON esistono** (103): `scope_unpark`, `scope_home`/`scope_go_home`/
`scope_search_home`, `scope_set_park_type`, `set_user_location` sul 4700,
`scope_get_utc_time`. L'unico comando di parcheggio e' `scope_park` — ⚠️ con
params qualsiasi **esegue** (code 0), non e' sondabile a vuoto.

### Cosa NON era la causa (escluso per esperimento)
Mount parcheggiato (`scope_park` ripetuto: nessun effetto), tracking spento
(acceso: nessun effetto), `time_offset` `"-0"` vs `"1"` (provati entrambi),
bersaglio specifico (fallivano anche coord diverse), `is_home_succeed:false`
(resta false anche a goto funzionante). Il link seriale era sano per tutta la
durata del guasto: il mount rispondeva a tracking e park e i dati erano live.

### Watchdog di stallo (aggiunto lo stesso giorno)
`is_plan_started` e `capture.is_working` erano **entrambi true** mentre il mount
rifiutava 3162 goto: nessun allarme per 2h15m. Il progresso VERO e' il residuo
del piano (`get_plan`, lo stesso che distingue 🏁 da ⚠️). Se non scende per
`asiair.plan_stall_minutes` (default 20, `first_delay` escluso) → 🛑 su
Telegram, ripetuto col cooldown degli alert. **Solo avviso**: l'agente non
tocca mai una ripresa in corso.

## Script
- `asiair_status.py` — snapshot stato su 4700 (read-only).
- `asiair_discover.py [porta]` — enumeratore getter (oracolo 103).
- `asiair_find_start.py` — sweep guardato dei verbi d'avvio (4700).
- `asiair_probe_ports.py` — identifica il canale di controllo tra le porte.
- `asiair_probe_actions.py` / `asiair_probe_capture.py` — sonde d'azione (4400).

### Struttura di `get_enabled_plan` (lettura reale 2026-12-07, piano "Sideris")
Letta a sessione chiusa con il codice del dump per Deep Sky Planner (`sfro_mqtt._plan_dump_write`).
- **Piano**:
  - `id`, `plan_name`, `enable`, `is_plan_started`, `cur_id` (= `id` del target corrente);
  - `left_time_sec`/`total_time_sec`, `left_size_m`/`total_size_m`;
  - `start_time`/`end_time` = `{"type":"none"}` se non programmati;
  - azioni di fine piano: `merid_flip`, `mount_end_action` ("home"), `focuser_go_home`, `caa_go_home`, `shutdown_pi`, `start_guide`, `close_cooler`, `wait_cooling`.
- **Target**:
  - `id`, `enable`, `target_name`/`target_original_name`, `obj_type`;
  - **`target_coord` = [AR in ORE, Dec in gradi]** (es. NGC 1333 → [3.488204, 30.924913]);
  - `target_angle` (CAA), `cur_id` (seq corrente);
  - `left_time_sec`/`total_time_sec`: **includono i tempi morti**, ad esempio 140×300 s = 42 000 s contro 42 983 dichiarati. Valgono 0 sui target disabilitati;
  - `group_by_slot`, `delay_first`, `delay_between_frame`, `extra_sec_per_target`, `real_start_date`/`real_end_date` (vuoti prima della ripresa), `code`/`error`.
- **Seq**:
  - `id`, `type`, `filter` (indice ruota), `exp` (s, float), `gain`, `bin`, `repeat`, `lapsed`, `enable`, `autoexp`, `suffix`, `capture_index`.
- **`get_app_state.capture.progress`**: `targets{total,lapse}`, `cur_plan`, `cur_target{total,lapse,target_name,id}`, `cur_seq{total,lapse,frame_type,id}`, `plan_end`.
