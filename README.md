# TCP Challenge 2026

Web app per la TCP Challenge 2026 (Università di Trento): abbinamenti con formato svizzero,
inserimento dei risultati da telefono, tabellone per il proiettore, area admin.

Un solo processo Python (FastAPI + Jinja2 + `sqlite3`), pagine renderizzate dal server,
niente build step. Interfaccia in italiano.

| Pagina        | Chi la usa | Cosa fa |
|---------------|------------|---------|
| `/` (anche `/tabellone`) | proiettore e telefoni | abbinamenti, "dove gioco?", classifica (linguette); si aggiorna ogni 5 s. Ogni vista mostra tutte le righe: sul proiettore in colonne, da telefono in un'unica tabella verticale |
| `/inserisci`  | studenti (telefono) | matricola → conferma → tavolo, avversario, ruoli → inserimento esito andata/ritorno (pulsante "Invia risultato" sul tabellone) |
| `/admin`      | organizzatori | giocatori, round, correzione risultati, export CSV, backup |

## Regole implementate

Questa sezione spiega come funziona il torneo, anche a chi non ha mai visto un torneo.
In fondo c'è un riassunto tecnico per chi mette mano al codice.

### Il torneo in breve

Il formato si chiama **svizzero**:

- **Nessuno viene eliminato.** Tutti giocano tutti i round.
- **Quanti round?** Dipende da quanti sono i giocatori: il numero di volte che bisogna dimezzarli
  per arrivare a 1, cioè ⌈log₂(giocatori)⌉. È il minimo perché, senza pareggi, alla fine resti un
  solo giocatore che ha vinto tutto.

  | Giocatori | 2 | 3–4 | 5–8 | 9–16 | 17–32 | 33–64 | 65–128 |
  |-----------|---|-----|-----|------|-------|-------|--------|
  | Round     | 1 | 2   | 3   | 4    | 5     | 6     | 7      |

  Il numero si decide quando viene generato il **round 1**, contando i giocatori attivi in quel
  momento, e poi non cambia più (neanche se qualcuno si ritira).
- **Chi arriva dopo non partecipa.** I giocatori si importano prima del round 1; dopo, l'import
  è bloccato e non si possono aggiungere studenti (torna possibile solo dopo un reset).
- **Check-in.** Prima del round 1 ognuno conferma la propria presenza dal tabellone ("Conferma
  presenza"). Al round 1 giocano solo i presenti: chi non ha confermato esce dal torneo, così
  nessuno vince a tavolino contro un assente.
- A ogni round ognuno affronta **un solo avversario**, scelto tra chi ha un punteggio simile al suo:
  i primi giocano con i primi, gli ultimi con gli ultimi. Così le sfide restano equilibrate.
- **Non si affronta mai due volte la stessa persona.**
- Alla fine vince chi ha fatto più punti; a parità di punti si usano gli spareggi spiegati sotto.

### Sfida, gare e ruoli

Ogni round, due studenti si siedono a un tavolo e fanno una **sfida**, composta da **due gare**:

- **Andata**: il giocatore A fa il **server**, il giocatore B fa il **client**.
- **Ritorno**: i ruoli si scambiano (A client, B server).

Sul tabellone, nella vista "Tavoli", a sinistra c'è chi fa il server all'andata.
Ognuno fa sempre una gara da server e una da client per sfida.

### Cosa si fa in una gara

Ogni gara è un esercizio TCP giocato dal vivo, dura **circa 5 minuti** e si svolge su carta
(o tablet). I due ruoli hanno obiettivi opposti:

| | **Client = mittente** | **Server = destinatario** |
|---|---|---|
| Obiettivo | eseguire correttamente il protocollo | complicare il più possibile la trasmissione |
| Cosa fa | parte da uno scenario estratto a caso tra quelli disponibili; invia i segmenti al destinatario secondo le regole di TCP; quando serve, esegue la procedura di timeout e ritrasmette | ha il controllo completo di cosa succede nella trasmissione: fa perdere segmenti o ACK, in qualsiasi misura; introduce ritardi di trasmissione; risponde con gli ACK |
| Inoltre | segnala le operazioni errate dell'avversario | segnala le operazioni errate dell'avversario |

Entrambi decidono a piacere il proprio **ritardo di elaborazione** di ciascun segmento.

**Chi vince la gara.** Si contano gli errori di ciascun giocatore: vince chi ne fa **meno**; con
lo stesso numero di errori è pareggio. È un errore:

- un'esecuzione sbagliata del protocollo (numero di segmenti errato, ritrasmissione sbagliata,
  ACK errati, …) **segnalata dall'avversario**;
- la segnalazione di un errore che non c'è.

Un errore corretto prima che l'avversario lo noti non conta, e non è un errore non accorgersi di
uno sbaglio dell'avversario. Se l'avversario non si presenta, la vittoria è a tavolino.

**Materiale ammesso:** slide, macchina a stati di TCP ed esercizi già svolti. Niente LLM né
Internet. Nei casi dubbi si chiama un tutor (con moderazione).

### Punti (Pt)

Ogni **gara** vale:

| Esito    | Punti |
|----------|-------|
| vittoria | 1     |
| pareggio | 0,5   |
| sconfitta| 0     |

I punti della **sfida** sono la somma delle due gare, quindi al massimo 2. Esempi:

- vinci andata e ritorno → **2 a 0**
- vinci l'andata e pareggi il ritorno → **1,5 a 0,5**
- vinci una gara e perdi l'altra → **1 a 1**
- pareggi entrambe → **1 a 1**

In classifica conta il totale dei punti di tutti i round.

### Il bye (turno di riposo)

Le sfide sono 1 contro 1: se in un round i giocatori sono in numero **dispari**, uno resta senza
avversario. Si dice che quel giocatore **ha il bye**.

- **Non gioca** in quel round e non ha un tavolo.
- **Prende 2 punti**, come se avesse vinto 2 a 0: non è colpa sua se è rimasto senza avversario.
- Lo si può avere **una sola volta** per torneo.
- Tocca al **più basso in classifica** tra chi non l'ha ancora avuto (nel round 1 è casuale), così
  il "regalo" di 2 punti non avvantaggia chi è già in testa.
- **Non conta** né per il Buchholz (non c'è un avversario) né come gare vinte (non si gioca nessuna gara).

Sul tabellone compare come "Bye (2 punti): Nome", e in "Dove gioco?" al posto del tavolo c'è scritto
**BYE**. Lo studente, inserendo la matricola, vede "hai il bye" e non deve inserire niente.
Con un numero pari di giocatori il bye non c'è.

### Classifica e spareggi

La classifica si ordina con questi criteri, **uno dopo l'altro**: si passa al successivo solo se
due giocatori sono ancora pari.

**1. Punti (Pt)** — chi ne ha di più sta sopra.

**2. Buchholz (Bu)** — è la **somma dei punti attuali di tutti gli avversari che hai affrontato**.
Serve a premiare chi ha avuto un torneo più difficile. Esempio, con Mario e Luca entrambi a 4 punti:

- Mario ha affrontato avversari che adesso hanno 3, 4 e 5 punti → Buchholz **12**
- Luca ha affrontato avversari che adesso hanno 1, 2 e 2 punti → Buchholz **5**

Mario ha fatto gli stessi punti contro avversari più forti, quindi sta sopra Luca.
Il Buchholz **cambia durante il torneo**, perché i tuoi ex avversari continuano a giocare e a fare punti.

**3. Scontro diretto (SD)** — se due giocatori sono ancora pari (stessi punti e stesso Buchholz),
si guarda **come è andata la sfida tra loro due**: sta sopra chi ha fatto più punti in quella sfida.
Esempio: Mario e Luca sono pari su tutto, ma quando si sono affrontati Mario ha vinto 1,5 a 0,5 →
Mario sta sopra.
Se i pari sono tre o più, lo scontro diretto vale solo se **si sono affrontati tutti tra loro**;
altrimenti il criterio non si usa e nella colonna SD compare "–" (è il caso più frequente).

**4. Gare vinte (GV)** — il numero di singole gare (andate e ritorni) vinte. Premia chi ha vinto
di più rispetto a chi ha pareggiato tanto.

**Pari su tutto**: stessa posizione in classifica (per esempio due giocatori entrambi "15°"),
mostrati in ordine alfabetico.

La classifica è sempre **ricalcolata dai risultati**: se un risultato viene corretto, anche di un
round vecchio, punti e spareggi di tutti si aggiornano da soli.

### Come vengono decisi gli abbinamenti

- **Round 1**: a sorte.
- **Dal round 2**: si mettono i giocatori in ordine di classifica e si accoppiano dall'alto:
  il 1° col 2°, il 3° col 4°, e così via. Se due vicini si sono già affrontati, l'app cerca la
  combinazione più vicina possibile in cui nessuno ritrova un avversario già incontrato.
- I giocatori **ritirati** non vengono più abbinati (restano in classifica con i punti già fatti).
- Ogni tavolo ha un numero; si vede sul tabellone e sulla pagina dello studente.

### Inserimento dei risultati

- A fine sfida **uno dei due giocatori** inserisce l'esito dal telefono, dal **proprio** punto di
  vista: "ho vinto / pareggio / ho perso" per la gara da server e per quella da client. L'app capisce
  da sola chi era A e chi era B.
- **Vale il primo invio** del tavolo: dopo, né lui né l'avversario possono modificarlo dal telefono.
  L'avversario vede il risultato registrato con la scritta "Se non è corretto, avvisa gli
  organizzatori": le correzioni le fanno solo gli organizzatori dalla pagina admin.
- Se un round viene chiuso e un tavolo **non ha inserito il risultato**, quella sfida vale **0 a 0**
  (nessuno prende punti). Gli organizzatori possono comunque inserirlo o correggerlo dopo.

### Riassunto tecnico

- Gara: 1 / 0,5 / 0. Sfida = andata + ritorno. Andata: A server, B client; ritorno invertito.
- Bye: 2 punti, al più basso in classifica senza bye, max 1 a testa; escluso da Buchholz e gare vinte.
- Tavolo senza risultato a round chiuso: 0–0, ma la sfida conta come giocata (niente rivincita,
  avversario incluso nel Buchholz).
- Classifica: punti → Buchholz (punti attuali degli avversari) → scontro diretto (solo se tutti i
  pari si sono affrontati) → gare vinte → stessa posizione. Derivata da `v_game_points`, mai salvata.
- Abbinamento: round 1 casuale; poi ordine di classifica, accoppiamento adiacente dall'alto senza
  rivincite, con backtracking. Nello stesso gruppo di punteggio si preferiscono avversari con
  esigenza di ruolo complementare (bilanciamento server/client). Con ≥ 14 giocatori e 6 round un
  abbinamento senza rivincite esiste sempre (teorema di Dirac); con ⌈log₂ n⌉ round non sono mai
  servite rivincite nelle simulazioni (2–30 giocatori, 300 tornei ciascuno). Se mai servissero,
  l'algoritmo le ammette e le segnala.
- Numero di round: `TCP_NUM_ROUNDS` se impostata, altrimenti ⌈log₂(giocatori attivi)⌉ calcolato e
  salvato (tabella `torneo`) alla generazione del round 1.
- Risultati: per gli studenti vale il primo invio (controllo dentro `BEGIN IMMEDIATE`, due invii
  simultanei non passano entrambi); l'admin sovrascrive con UPSERT o cancella. Storico completo in
  `result_log`.
- Giocatori: solo import CSV, bloccato dopo la generazione del round 1 (riaperto da un reset).

## Installazione (sviluppo)

Serve Python ≥ 3.11.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# test (logica, DB, pagine): ~10 secondi
.venv/bin/pytest -q

# avvio locale
TCP_ADMIN_PASSWORD=prova .venv/bin/uvicorn app.main:create_app --factory --reload
```

Per provarla dal telefono senza pubblicarla: aggiungi `--host 0.0.0.0 --port 8080` e apri
`http://<IP-del-computer>:8080/` dal telefono collegato allo stesso Wi-Fi (le reti tipo eduroam
spesso isolano i dispositivi: in quel caso usa l'hotspot del telefono).

Poi apri <http://127.0.0.1:8000/admin> (password `prova`), importa `deploy/giocatori-esempio.csv`
e genera il round 1.

## Configurazione (variabili d'ambiente)

| Variabile | Default | Note |
|-----------|---------|------|
| `TCP_ADMIN_PASSWORD` | — | **obbligatoria** |
| `TCP_SECRET_KEY` | casuale ad ogni avvio | firma del cookie admin; se manca, a ogni riavvio bisogna rifare il login |
| `TCP_DB_PATH` | `data/torneo.db` | la cartella viene creata se non esiste |
| `TCP_BACKUP_DIR` | `backups` | un file `torneo-r{N}-{timestamp}.db` a ogni chiusura di round |
| `TCP_NUM_ROUNDS` | automatico | vuota = ⌈log₂(giocatori attivi)⌉, fissato al round 1 (40–64 giocatori → 6). Impostala solo per forzare un numero preciso |
| `TCP_ROOT_PATH` | vuoto | sottopercorso se pubblicata come `https://host/tcp/` → `/tcp` |
| `TCP_NOME_TORNEO` | `TCP Challenge 2026` | titolo mostrato nelle pagine |
| `TCP_HOST` | `0.0.0.0` | indirizzo di ascolto; solo per il servizio systemd |
| `TCP_PORT` | `8000` | porta di ascolto (≥ 1024 senza root); solo per il servizio systemd |

## Deploy sul server

Non servono `sudo` né nginx: l'app gira con il proprio account come servizio systemd *utente* e
uvicorn risponde direttamente ai client sulla porta 8000.

Il modo più semplice è lo script, che esegue i passi qui sotto, controlla che il server risponda
e al primo avvio genera password admin e chiave (la password viene stampata a video):

```bash
scripts/run_server.sh
```

Si può rilanciare per aggiornare l'app: database, backup e configurazione restano, ma il server
viene riavviato, quindi evita di farlo durante un round.

Gli stessi passi a mano, dalla cartella del repository:

```bash
# 1. cartelle e dipendenze (Python ≥ 3.11)
mkdir -p ~/tcp-challenge
chmod 700 ~/tcp-challenge                # il database contiene le matricole
cp -r app requirements.txt ~/tcp-challenge/
python3 -m venv ~/tcp-challenge/.venv
~/tcp-challenge/.venv/bin/pip install -r ~/tcp-challenge/requirements.txt

# 2. configurazione
install -m 600 deploy/tcp-challenge.env.example ~/tcp-challenge/tcp-challenge.env
nano ~/tcp-challenge/tcp-challenge.env   # password admin + TCP_SECRET_KEY (ed eventualmente TCP_PORT)

# 3. servizio systemd utente
mkdir -p ~/.config/systemd/user
cp deploy/tcp-challenge.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now tcp-challenge

# 4. tiene il servizio attivo dopo il logout e lo fa ripartire dopo un riavvio del server
loginctl enable-linger

# controllo
systemctl --user status tcp-challenge
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/    # deve stampare 200
journalctl --user -u tcp-challenge -f    # log
```

L'app è su `http://<nome-o-IP-del-server>:8000/` (l'IP si vede con `hostname -I`).

**Prima del torneo, prova l'indirizzo da un telefono collegato alla rete degli studenti.** Il `curl`
qui sopra controlla solo la macchina stessa: un firewall o la separazione tra reti (per esempio
eduroam e rete dei server) possono bloccare la porta, e aprirla richiede l'amministratore di rete.

Per aggiornare l'app, dalla cartella del repository:

```bash
cp -r app requirements.txt ~/tcp-challenge/
~/tcp-challenge/.venv/bin/pip install -r ~/tcp-challenge/requirements.txt
systemctl --user restart tcp-challenge
```

Se `loginctl enable-linger` viene rifiutato e l'amministratore non può abilitarlo, si può avviare
l'app in una sessione `tmux`, che però non riparte dopo un riavvio del server e, su alcuni sistemi,
si chiude al logout:

```bash
cd ~/tcp-challenge
umask 077
set -a; . ./tcp-challenge.env; set +a
.venv/bin/uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --workers 1
```

Note:
- **Niente HTTPS:** senza un reverse proxy il traffico è in chiaro, compresa la password admin.
  Per usare l'area admin da fuori dal server conviene un tunnel SSH: `ssh -L 8000:127.0.0.1:8000
  utente@server`, poi `http://127.0.0.1:8000/admin`. Evita di fare il login admin da una rete Wi-Fi
  condivisa, e tieni presente che `/admin` resta comunque raggiungibile da chi vede la porta.
- **Server condiviso:** la cartella `~/tcp-challenge` e il file `.env` sono leggibili solo dal
  proprietario, ma la porta è aperta a tutti gli utenti della macchina. Se la 8000 è occupata
  (`ss -ltn`), imposta un'altra porta ≥ 1024 con `TCP_PORT`.
- **HTTPS con nginx:** se l'amministratore può configurare un reverse proxy, passagli
  `deploy/nginx.conf.example` e imposta `TCP_HOST=127.0.0.1`. L'indirizzo del proxy deve essere
  quello indicato in `--forwarded-allow-ips` nel servizio (`127.0.0.1` se è sulla stessa macchina).
- Un solo worker uvicorn basta e va bene: SQLite in modalità WAL gestisce letture concorrenti e
  serializza le scritture (`busy_timeout=5000`). La modalità WAL non funziona su dischi di rete:
  se la home è su NFS (`df -T ~`), metti `TCP_DB_PATH` su un disco locale.
- Il font JetBrains Mono è caricato da Google Fonts; se la rete interna non esce su Internet si
  usa automaticamente il monospace di sistema.
- Il cookie admin è `Secure` solo se la richiesta arriva in HTTPS (via `X-Forwarded-Proto`).

## Usare un Mac come server

Per un torneo in aula (anche 20–60 studenti) basta un Mac collegato alla stessa rete Wi-Fi dei
telefoni:

```bash
scripts/run_locally.sh            # porta 8080; PORTA=9000 scripts/run_locally.sh per cambiarla
```

- Al primo avvio chiede la password admin e crea `torneo.env` (escluso da git, leggibile solo da
  te) con password e chiave segreta fissa: riavviando il server non si perde il login admin.
  Per cambiare password basta modificare quel file.
- Stampa l'indirizzo da dare agli studenti (es. `http://192.168.1.20:8080/`). L'indirizzo
  cambia con la rete: controllalo il giorno stesso.
- Usa `caffeinate`, quindi finché il server è acceso il Mac non va in stop. Tienilo in carica e
  non chiudere il coperchio (a meno che non sia collegato a un monitor esterno).
- Avvisa se il Mac è a batteria o se il firewall di macOS è attivo.
- Database in `data/torneo.db`, backup in `backups/`. Ctrl+C per fermare.

**Prova la rete prima**: alcune reti universitarie (eduroam) isolano i dispositivi tra loro e i
telefoni non vedono il Mac. Fai una prova nell'aula con un paio di telefoni; se non va, serve un
router Wi-Fi portatile (l'hotspot del telefono regge pochi dispositivi).

## Giorno del torneo

1. **Admin → Giocatori**: importa il CSV (`matricola;nome;cognome`; va bene anche la virgola come
   separatore, e le colonne vuote in fondo alla riga vengono ignorate). Re-importare lo stesso file non crea duplicati. **L'import è possibile solo prima del round 1.**
2. **Check-in.** Proietta `/`: finché il round 1 non è generato, sul tabellone c'è il pulsante
   **"Conferma presenza"** e il contatore "presenti N/M". Ogni studente inserisce la matricola e
   tocca "Sì, confermo la presenza" (la matricola resta memorizzata sul telefono per il resto del
   torneo). Da **Admin → Giocatori** vedi chi manca e puoi segnare presenti o assenti a mano
   (c'è anche "Segna tutti presenti", utile se fate l'appello a voce).
3. **Admin → Round → "Genera round 1"**: giocano **solo i presenti**. Se qualcuno non ha confermato
   l'app chiede conferma e mostra quanti verranno esclusi; gli esclusi escono dal torneo (niente
   abbinamenti, classifica e tabellone; in `bonus.csv` hanno 0) e non possono più rientrare. In quel
   momento si fissa anche il numero di round (⌈log₂ presenti⌉) e il check-in si chiude.
4. Gli studenti aprono `/` dal telefono, toccano "Invia", inseriscono la matricola (resta memorizzata sul
   dispositivo) e vedono tavolo, avversario e ruoli. A fine sfida inseriscono l'esito dal proprio
   punto di vista ("ho vinto / pareggio / ho perso"). Vale il primo invio del tavolo: se c'è un
   errore, lo corregge l'admin (Admin → Round, oppure "storico" sul tavolo).
5. Quando la barra "mancano N tavoli" arriva a zero: **"Chiudi round N e genera il N+1"**.
   Se mancano risultati l'app chiede conferma (valgono 0–0). Un doppio clic non fa danni.
   A ogni chiusura viene salvato un backup in `TCP_BACKUP_DIR`.
6. Studente assente o che abbandona: **Giocatori → Ritira** (non sarà più abbinato). Per il round
   in corso l'admin inserisce a mano il risultato del suo tavolo.
7. **Podio a sorpresa.** Dall'inizio dell'ultimo round, sul tabellone e sulle pagine degli
   studenti le prime tre posizioni della classifica non mostrano né il nome (`? ? ?`) né punti e
   spareggi (`?`). Dopo aver
   chiuso l'ultimo round, al posto di "Genera round" compare **"Mostra terzo classificato"**: ogni
   clic svela una posizione sul tabellone (entro 5 secondi), poi il pulsante diventa "Mostra
   secondo classificato", "Mostra primo classificato" e infine sparisce. Con i pari merito si
   svelano insieme tutti i giocatori della stessa posizione e le posizioni inesistenti si saltano
   (es. due primi: terzo → primi). Un doppio clic non svela due posizioni. Il reset riparte da capo.
8. A fine torneo: **classifica.csv** e **risultati.csv** dal menu admin (separatore `;`, si
   aprono direttamente in Excel). C'è anche **bonus.csv** (`nome;cognome;matricola;bonus`):
   `bonus` vale **1** se il giocatore ha partecipato all'intera competizione, cioè non si è
   ritirato, compare in tutti i round (il bye conta come partecipazione) e tutte le sue sfide
   hanno un risultato registrato; altrimenti **0**. Chi se ne va durante una sfida senza dire
   niente lascia il tavolo senza risultato e quindi non prende il bonus (e nemmeno il suo
   avversario, finché l'admin non inserisce il risultato a mano).

### Tabellone

- Le linguette Tavoli / Dove gioco / Classifica cambiano vista; nessuna rotazione automatica.
  Da URL: `/?vista=classifica` (o `abbinamenti`, `indice`) — utile per il PC del proiettore.
- Sul proiettore ogni vista mostra tutte le righe in colonne affiancate; il carattere si riduce da
  solo quanto serve per far stare tutto sullo schermo.
- Da telefono (schermo stretto o touch, anche in orizzontale) ogni vista è un'unica tabella che scorre.
- CSS e JS hanno la versione nell'URL (`?v=…`): dopo un aggiornamento i browser non usano la copia in cache.
- I tavoli ancora senza risultato sono evidenziati in giallo.
- Se il server non risponde compare "RST — connessione al server persa" e i dati restano visibili.

### Reset (dopo una prova)

In fondo alla pagina **Admin → Round** c'è il pannello **Reset**, con due modalità:

- **Azzera torneo**: cancella round, abbinamenti, risultati e il numero di round fissato; tiene i
  giocatori (tutti di nuovo attivi, compresi gli esclusi) e riapre il check-in: le presenze vanno
  confermate di nuovo. È quello da usare dopo una prova.
- **Cancella tutto**: toglie anche i giocatori; poi si reimporta il CSV.

Per confermare bisogna scrivere `RESET`. Prima di cancellare viene sempre salvato un backup
(`torneo-prima-del-reset-….db` in `TCP_BACKUP_DIR`); se il backup fallisce non si cancella nulla.

### Ripristino da backup

```bash
systemctl --user stop tcp-challenge
cp ~/tcp-challenge/backups/torneo-r3-AAAAMMGG-HHMMSS.db ~/tcp-challenge/data/torneo.db
rm -f ~/tcp-challenge/data/torneo.db-wal ~/tcp-challenge/data/torneo.db-shm
systemctl --user start tcp-challenge
```

## Test di carico

```bash
.venv/bin/python scripts/load_test.py                    # 50 client × 4 invii in parallelo
.venv/bin/python scripts/load_test.py --clienti 64 --invii 10
```

Avvia un vero server uvicorn su un DB temporaneo e fa partire tutti i client insieme; ogni client
prova a inviare più volte il risultato del proprio tavolo, alternando i due giocatori. Verifica che
per ogni tavolo passi **esattamente un** invio (gli altri vengono rifiutati), che il risultato
salvato coincida con quell'invio e che lo storico contenga solo gli invii accettati.

## Struttura

```
app/
  pairing.py      abbinamento svizzero (puro, testato con simulazioni di tornei interi)
  standings.py    classifica e spareggi (puro)
  outcomes.py     esiti, inversione del punto di vista, punteggi, "1,5"
  names.py        etichette e disambiguazione omonimi ("Rossi M.")
  tournament.py   servizi su SQLite: round, risultati, import/export, backup
  schema.sql      tabelle, vincoli, trigger, view v_game_points
  db.py config.py auth.py main.py
  routes/         student.py, board.py, admin.py
  templates/ static/
tests/            pytest: pairing, standings, outcomes, names, tournament (DB), pages
scripts/load_test.py
deploy/           systemd, env, nginx, CSV di esempio
```

I vincoli importanti stanno anche nel database: un solo round aperto (indice parziale), nessun
giocatore due volte nello stesso round (tabella `participations` riempita da trigger),
abbinamenti non modificabili, niente risultato sul bye. La generazione di un round avviene in
una transazione `BEGIN IMMEDIATE` e porta il numero del round atteso, quindi due clic
contemporanei ne creano uno solo.

## Licenza

Rilasciato con licenza [MIT](LICENSE).
