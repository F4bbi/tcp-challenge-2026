"""Genera poster_it.pdf e poster_en.pdf (A0 verticale) per "L'università in ascolto" (UniTrento, 4/12/2026).

Uso, dalla radice del repository:
    .venv/bin/python poster/build.py              # poster/poster_it.pdf e poster/poster_en.pdf

Serve Google Chrome (percorso in CHROME). Il PDF viene stampato da poster.html.j2 con i testi qui sotto.
Le schermate in assets/ vengono da un torneo dimostrativo con nomi fittizi.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _faces(family: str, files: dict[tuple[int, str], str]) -> list[tuple[str, str, int, str]]:
    return [(family, f'url("assets/{name}")', weight, style) for (weight, style), name in files.items()]


# TeX Gyre Heros: clone libero di Helvetica / Helvetica Condensed, font di supporto dell'identità
# visiva UniTrento. Heros per il testo, Heros Cn per titoli, numeri ed etichette.
FONT = {
    "faces": _faces("TeX Gyre Heros", {
        (400, "normal"): "texgyreheros-regular.otf", (700, "normal"): "texgyreheros-bold.otf",
        (400, "italic"): "texgyreheros-italic.otf",
    }) + _faces("TeX Gyre Heros Cn", {(700, "normal"): "texgyreheroscn-bold.otf"}),
    "body": '"TeX Gyre Heros"', "head": '"TeX Gyre Heros Cn"', "head_weight": 700,
    "mono": '"TeX Gyre Heros Cn"',
}

TEXT = {
    "it": {
        "event_name": "L’università in ascolto",
        "event_where": "Rovereto, 4 dicembre 2026",
        "title": "Un’esperienza di apprendimento attraverso un torneo a sistema svizzero",
        "affil": "Studenti della laurea magistrale in Computer Science, tutor del corso di Reti",
        "dept": "Dipartimento di Ingegneria e Scienza dell’Informazione (DISI), Università di Trento",
        "s1_title": "Contesto",
        "s1_body": [
            "Il corso di <b>Reti</b> dell’Università di Trento sperimenta da alcuni anni metodi di "
            "apprendimento attivo: il team-based learning ha portato a voti più alti all’esame, "
            "meno bocciature e un’alta soddisfazione degli studenti<sup>2</sup>.",
            "Alcune parti del corso, però, si esercitano ancora in modo tradizionale. Il "
            "funzionamento del Transmission Control Protocol (TCP), con numeri di sequenza, "
            "riscontri (ACK), timeout e ritrasmissioni, si impara soprattutto svolgendo esercizi: "
            "di solito è un lavoro <b>individuale</b>, su carta, e il riscontro arriva solo dopo, "
            "quando le soluzioni vengono discusse.",
            "Alle esercitazioni, poi, c’è chi ha già studiato l’argomento e chi lo affronta quasi "
            "per la prima volta: un confronto tra livelli troppo distanti rende l’esercizio troppo "
            "difficile per alcuni e poco stimolante per altri.",
            "L’obiettivo è far esercitare tutta la classe su TCP in un’unica sessione, con "
            "<b>feedback immediato tra pari</b>, sfide equilibrate e nessuno escluso. Si vuole anche "
            "favorire l’interazione tra compagni di corso e rendere l’esercitazione piacevole: ogni "
            "sfida si gioca faccia a faccia, quindi gli studenti devono <b>confrontarsi</b>.",
        ],
        "s2_title": "La sfida",
        "s2_body": [
            "Gli studenti si sfidano <b>uno contro uno</b> su esercizi di TCP. Ogni incontro ha due "
            "gare di circa 5 minuti, con i ruoli invertiti: il <b>mittente</b> deve applicare "
            "correttamente il protocollo, il <b>destinatario</b> cerca di metterlo in difficoltà, "
            "per esempio perdendo dei pacchetti.",
            "Ognuno segnala gli errori dell’altro: vince la gara chi ne commette meno "
            "(1 punto, ½ al pareggio).",
        ],
        "s3_title": "Il sistema svizzero",
        "s3_items": [
            "<b>Nessuno viene eliminato</b>: tutti giocano tutti i round.",
            "Dopo il primo round, sorteggiato, ognuno affronta chi ha <b>un punteggio simile</b>, "
            "mai due volte la stessa persona: le sfide restano equilibrate per tutti.",
        ],
        "s4_title": "Una piattaforma web per il torneo",
        "s4_body": [
            "Sviluppata dai tutor con l’aiuto di assistenti di programmazione basati sull’IA e usata "
            "dal browser del telefono, senza app da installare; lo stile richiama le piattaforme dei "
            "tornei online di scacchi.",
            "A ogni round lo studente vede sul telefono in quale tavolo gioca, contro chi e con quale ruolo; a "
            "fine sfida uno dei due inserisce l’esito dal proprio punto di vista. La classifica si "
            "aggiorna in tempo reale sul tabellone proiettato in aula e alla fine il podio viene "
            "svelato a sorpresa.",
        ],
        "cap_board": "Tabellone in aula con la classifica live",
        "cap_phone1": "Tavolo, avversario e ruoli",
        "cap_phone2": "Inserimento dell’esito",
        "repo_label": "Codice open source",
        "s5_title": "Risultati",
        "big_label": "partecipanti",
        "answered": "<b>{n}</b> hanno risposto al questionario ({p}%).",
        "recommend": ("consiglierebbe la challenge", "molto improbabile", "molto probabile"),
        "useful": ("la trova più utile degli esercizi tradizionali", "meno utile", "molto più utile"),
        "fair": ("giudica gli abbinamenti molto o del tutto equi", "poco equi", "del tutto equi"),
        "study_title": "Giudizio positivo a ogni livello di preparazione",
        "study_note": "Studenti divisi per quanto avevano già studiato TCP: in ogni gruppo, quota "
                      "che la trova più utile e che giudica equi gli abbinamenti.",
        "study_groups": ("per niente o poco", "in parte", "abbastanza", "completamente"),
        "study_series": ("più utile", "abbinamenti equi"),
        "races_title": "Sfide equilibrate per tutti",
        "races_note": "Esito delle gare per terzo della classifica finale.",
        "races_rows": ("primo terzo", "terzo centrale", "ultimo terzo"),
        "races_legend": ("vittorie", "pareggi", "sconfitte"),
        "s6_title": "Implicazioni per la didattica",
        "s6_items": [
            ("L’errore diventa materia di studio",
             "Trovare e segnalare gli errori fa parte del gioco: si impara sia eseguendo sia controllando."),
            ("Equità",
             "Davanti a un pari livello si corregge, si chiede e si ragiona insieme con meno "
             "soggezione."),
            ("Inclusione",
             "Nessuno esce dopo una sconfitta e ogni sfida è l’occasione per conoscere un "
             "compagno nuovo."),
            ("Trasferibile",
             "Adatto ad ogni argomento con procedure verificabili: bastano un portatile e i "
             "telefoni degli studenti."),
        ],
        "limits_title": "Limiti",
        "limits": "Le risposte sono autovalutazioni e l’apprendimento non è stato misurato. Molte "
                  "gare finiscono in pareggio, soprattutto nell’ultimo terzo e nei turni avanzati: "
                  "segno di equilibrio, ma forse anche di errori non segnalati. Gli errori non notati "
                  "possono restare senza correzione, nonostante i tutor girassero tra i tavoli e la revisione "
                  "finale degli errori più comuni.",
        "equal_contribution": "Contributo paritario.",
        "footer_note": "Schermate da un torneo dimostrativo con nomi fittizi.",
    },
    "en": {
        "event_name": "The Listening University",
        "event_where": "Rovereto, 4 December 2026",
        "title": "A Learning Experience Through a Swiss-\u2060System Tournament",
        "affil": "MSc students in Computer Science, tutors for the Computer Networks course",
        "dept": "Department of Information Engineering and Computer Science (DISI), University of Trento",
        "s1_title": "Context",
        "s1_body": [
            "The <b>Computer Networks</b> course at the University of Trento has been experimenting "
            "with active learning for some years: team-based learning led to higher exam scores, "
            "fewer failures and high student satisfaction<sup>2</sup>.",
            "However, some parts of the course are still practised in a traditional way. Students "
            "learn how the Transmission Control Protocol (TCP) handles sequence numbers, "
            "acknowledgements, timeouts and retransmissions mostly by solving exercises: usually "
            "<b>individual</b> work on paper, with feedback only later, when the solutions are "
            "discussed.",
            "Moreover, some students come to the practice sessions having already studied the "
            "topic, while others have barely started: matching very different levels makes the "
            "exercise too hard for some and not challenging enough for others.",
            "The goal is to have the whole class practise TCP in a single session, with "
            "<b>immediate peer feedback</b>, balanced matches and no one left out. A further aim is "
            "to encourage interaction among classmates and make practice enjoyable: every match is "
            "played face to face, so students have to <b>talk to each other</b>.",
        ],
        "s2_title": "The challenge",
        "s2_body": [
            "Students compete <b>one-on-one</b> on TCP exercises. Each match has two games of about "
            "5 minutes, with roles swapped: the <b>sender</b> must apply the protocol correctly, "
            "while the <b>receiver</b> tries to make things difficult, for example by losing "
            "packets.",
            "Each player flags the other’s mistakes: whoever makes fewer wins the game "
            "(1 point, ½ for a draw).",
        ],
        "s3_title": "The Swiss system",
        "s3_items": [
            "<b>No one is eliminated</b>: everyone plays every round.",
            "After a random first round, everyone meets a player with a <b>similar score</b>, never "
            "the same person twice, so matches stay balanced for everyone.",
        ],
        "s4_title": "A web platform for the tournament",
        "s4_body": [
            "Built by the tutors with the help of AI coding assistants and used from the phone’s "
            "browser, with no app to install; its style recalls online chess tournament platforms.",
            "In each round, students see on their phone where they play, against whom and in which "
            "role; after the match, one of the two enters the result from their own point of view. "
            "The standings update live on the board projected in the classroom, and the podium is "
            "revealed as a surprise at the end.",
        ],
        "cap_board": "Classroom board with live standings",
        "cap_phone1": "Table, opponent and roles",
        "cap_phone2": "Entering the result",
        "repo_label": "Open-source code",
        "s5_title": "Results",
        "big_label": "participants",
        "answered": "<b>{n}</b> answered the questionnaire ({p}%).",
        "recommend": ("would recommend the challenge", "very unlikely", "very likely"),
        "useful": ("found it more useful than traditional exercises", "less useful",
                   "much more useful"),
        "fair": ("rated the pairings very or completely fair", "slightly fair", "completely fair"),
        "study_title": "Positive at every level of preparation",
        "study_note": "Students grouped by how much they had studied TCP before the challenge: "
                      "share in each group finding it more useful and rating the pairings fair.",
        "study_groups": ("not at all / a little", "partly", "mostly", "completely"),
        "study_series": ("more useful", "fair pairings"),
        "races_title": "Balanced matches for everyone",
        "races_note": "Game outcomes by third of the final standings.",
        "races_rows": ("top third", "middle third", "bottom third"),
        "races_legend": ("wins", "draws", "losses"),
        "s6_title": "Implications for teaching",
        "s6_items": [
            ("Mistakes become learning material",
             "Finding and flagging mistakes is part of the game: students learn by executing and by "
             "checking."),
            ("Fairness",
             "With a peer of similar level it is less intimidating to correct, ask and work out "
             "the solution together."),
            ("Inclusion",
             "No one is out after a loss, and every match is a chance to get to know a new "
             "classmate."),
            ("Transferable",
             "Suits any topic with step-by-step verifiable procedures. All it takes is a laptop and "
             "the students’ phones."),
        ],
        "limits_title": "Limitations",
        "limits": "Survey data are self-reported and learning gains were not measured. Many games "
                  "end in a draw, especially in the bottom third and in later rounds: a sign of "
                  "balance, but possibly also of unflagged mistakes. Unnoticed mistakes may go "
                  "uncorrected, despite tutors circulating among the tables and a closing review of "
                  "common errors.",
        "equal_contribution": "Equal contribution.",
        "footer_note": "Screenshots from a demo tournament with fictitious names.",
    },
}

# Dati del questionario (62 risposte su 69 partecipanti) e del torneo, presi dai grafici di analisi.
PARTICIPANTS = 69
RECOMMEND = [1, 1, 5, 16, 39]          # 1 molto improbabile … 5 molto probabile
USEFUL = [0, 2, 2, 10, 22, 21, 5]      # 1 molto meno utile … 4 ugualmente utile … 7 molto più utile
FAIR = [0, 1, 11, 28, 22]              # 1 … 2 appena equi, 3 abbastanza, 4 molto, 5 del tutto equi
# Per livello di studio preliminare (1–2, 3, 4, 5): risposte, "più utile" (≥ 5), "equi" (≥ 4)
BY_STUDY = [(6, 4, 5), (17, 12, 13), (29, 25, 23), (10, 7, 9)]
# Esito delle gare per terzo della classifica finale (23 giocatori ciascuno): % vittorie, pareggi, sconfitte
RACES = [(32, 52, 16), (20, 59, 20), (10, 63, 27)]

# Scala grigio → rosso: i grigi sono i giudizi negativi o neutri, i rossi quelli positivi.
GREY2, GREY1, NEUTRAL, RED1, RED2, RED3 = "#8f9b95", "#c3ccc7", "#e6ebe8", "#f2a6b1", "#e05a6e", "#cf1f38"
DARK = {GREY2, RED2, RED3}
RACE_COLORS = [RED3, NEUTRAL, GREY2]   # vittorie, pareggi, sconfitte


def _segments(counts: list[int], colors: list[str]) -> list[dict]:
    return [{"n": n, "color": c, "dark": c in DARK} for n, c in zip(counts, colors) if n]


def results(t: dict) -> dict:
    """Percentuali calcolate dai conteggi, così testo e grafici non possono divergere."""
    answered = sum(RECOMMEND)
    pct = lambda part, whole: round(100 * part / whole)
    scales = [
        (t["recommend"], RECOMMEND, [GREY2, GREY1, NEUTRAL, RED2, RED3], 3),
        (t["useful"], USEFUL, [GREY2, GREY2, GREY1, NEUTRAL, RED1, RED2, RED3], 4),
        (t["fair"], FAIR, [GREY2, GREY1, NEUTRAL, RED2, RED3], 3),
    ]
    return {
        "participants": PARTICIPANTS,
        "answered": t["answered"].format(n=answered, p=pct(answered, PARTICIPANTS)),
        "scales": [
            {"pct": pct(sum(counts[first:]), sum(counts)), "text": text, "lo": lo, "hi": hi,
             "segments": _segments(counts, colors)}
            for (text, lo, hi), counts, colors, first in scales
        ],
        "study": [
            {"label": label, "n": n, "useful": pct(u, n), "fair": pct(f, n)}
            for label, (n, u, f) in zip(t["study_groups"], BY_STUDY)
        ],
        "races": [
            {"label": label, "segments": [{"n": v, "color": c, "dark": c in DARK}
                                          for v, c in zip(row, RACE_COLORS)]}
            for label, row in zip(t["races_rows"], RACES)
        ],
        "races_legend": list(zip(t["races_legend"], RACE_COLORS)),
        "races_note": t["races_note"],
    }


def render(template, lang: str) -> None:
    html = HERE / f"poster_{lang}.html"
    html.write_text(template.render(lang=lang, t=TEXT[lang], r=results(TEXT[lang]), font=FONT),
                    encoding="utf-8")
    pdf = HERE / f"poster_{lang}.pdf"
    subprocess.run(
        [CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
         "--virtual-time-budget=5000", f"--print-to-pdf={pdf}", html.as_uri()],
        check=True, capture_output=True,
    )
    html.unlink()
    print(f"{pdf.relative_to(ROOT)}: {pdf.stat().st_size / 1e6:.2f} MB", file=sys.stderr)


def main() -> None:
    env = Environment(loader=FileSystemLoader(HERE), autoescape=True)
    template = env.get_template("poster.html.j2")
    for lang in TEXT:
        render(template, lang)


if __name__ == "__main__":
    main()
