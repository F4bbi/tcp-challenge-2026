"""Pagina studente (mobile): matricola → conferma → partita → esiti → invio."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Form, Request

from .. import tournament as T
from ..main import get_conn, redirect, render
from ..outcomes import ETICHETTE_PERSONALI, PERSONALI, describe_score, to_canonical, to_personal

router = APIRouter()


def _client(request: Request) -> str:
    # Non leggere X-Forwarded-For da qui: senza proxy lo deciderebbe il client. Uvicorn lo applica
    # a request.client solo se la richiesta arriva da un proxy fidato (--forwarded-allow-ips).
    return (request.client.host if request.client else "")[:64]


def _player_or_error(request: Request, conn: sqlite3.Connection, m: str):
    player = T.get_player_by_matricola(conn, m)
    if player is None:
        return None, render(request, "student/index.html", status_code=404, matricola=T.normalize_matricola(m),
                            errore="RST — matricola non registrata. Controlla le cifre o chiedi agli organizzatori.")
    return player, None


@router.get("/inserisci")
def index(request: Request, nuovo: int = 0):
    return render(request, "student/index.html", matricola="", nuovo=bool(nuovo))


@router.post("/identifica")
def identifica(request: Request, matricola: str = Form(""), conn=Depends(get_conn)):
    m = T.normalize_matricola(matricola)
    if not m:
        return render(request, "student/index.html", status_code=400, matricola="", errore="Inserisci la matricola.")
    player, err = _player_or_error(request, conn, m)
    if err:
        return err
    return redirect(request, "/conferma", m=player.matricola)


@router.get("/conferma")
def conferma(request: Request, m: str = "", conn=Depends(get_conn)):
    player, err = _player_or_error(request, conn, m)
    if err:
        return err
    return render(request, "student/conferma.html", player=player,
                  checkin=not T.torneo_iniziato(conn) and not player.ritirato)


@router.post("/presenza")
def presenza(request: Request, m: str = Form(""), conn=Depends(get_conn)):
    """Check-in prima del round 1. A torneo iniziato non fa nulla: /partita spiega la situazione."""
    player, err = _player_or_error(request, conn, m)
    if err:
        return err
    if not player.ritirato:
        try:
            T.set_presente(conn, player.id, True)
        except T.CheckinError:
            pass
    return redirect(request, "/partita", m=player.matricola)


def _context(request: Request, conn: sqlite3.Connection, player: T.Player) -> dict:
    """Stato del giocatore nel round aperto."""
    s = request.app.state.settings
    numero = T.open_round(conn)
    num_rounds = T.planned_rounds(conn, s.num_rounds)
    ctx: dict = {"player": player, "numero": numero, "num_rounds": num_rounds, "match": None,
                 "classifica": None, "mio_nome": player.nome_completo}
    if player.escluso:   # non ha confermato la presenza prima del round 1: fuori dal torneo
        ctx["stato"] = "escluso"
        return ctx
    if not T.torneo_iniziato(conn):   # prima del round 1: check-in
        ctx["stato"] = "ritirato" if player.ritirato else "checkin"
        ctx["presenti"], ctx["iscritti"] = T.checkin_counts(conn)
        return ctx
    players = T.get_players(conn)
    labels, _ = T.labels(players)
    ctx["labels"] = labels
    ctx["mio_nome"] = labels[player.id]
    table = T.standings(conn, players)
    me = next((r for r in table if r.player_id == player.id), None)
    if me is not None and me.posizione in T.podio(conn, s.num_rounds, table).nascoste:
        me = None   # sul podio, non ancora svelato: niente spoiler
    ctx["classifica"] = me

    if numero is None:
        last = T.last_round(conn)
        ctx["stato"] = "fin" if last >= num_rounds else "listen"
        ctx["ultimo"] = last
        return ctx
    match = T.match_for_player(conn, player.id, numero)
    if match is None:
        ctx["stato"] = "ritirato" if player.ritirato else "assente"
        return ctx
    ctx["match"] = match
    if match.is_bye:
        ctx["stato"] = "bye"
        return ctx
    lato = "A" if match.a.id == player.id else "B"
    avversario = match.b if lato == "A" else match.a
    ctx.update(stato="partita", lato=lato, avversario=avversario, avv_nome=labels[avversario.id],
               ruolo_andata="SERVER" if lato == "A" else "CLIENT",
               ruolo_ritorno="CLIENT" if lato == "A" else "SERVER")
    if match.has_result:
        ctx["punteggio"] = describe_score(match.andata, match.ritorno, lato)
        ctx["mio_andata"] = to_personal(match.andata, lato)
        ctx["mio_ritorno"] = to_personal(match.ritorno, lato)
        if match.inserito_da == "admin":
            ctx["registrato_da"] = "Gli organizzatori hanno"
        elif match.inserito_da == lato:
            ctx["registrato_da"] = "Hai"
        else:
            ctx["registrato_da"] = f"{labels[avversario.id]} ha"
    return ctx


@router.get("/partita")
def partita(request: Request, m: str = "", ok: int = 0, conn=Depends(get_conn)):
    player, err = _player_or_error(request, conn, m)
    if err:
        return err
    ctx = _context(request, conn, player)
    return render(request, "student/partita.html", appena_inviato=bool(ok), etichette=ETICHETTE_PERSONALI, **ctx)


def _need_match(request, conn, m):
    """Per le schermate di inserimento: giocatore + partita aperta e ancora senza risultato
    (vale il primo invio: niente correzioni da parte degli studenti), altrimenti torna a /partita."""
    player, err = _player_or_error(request, conn, m)
    if err:
        return None, err
    ctx = _context(request, conn, player)
    if ctx["stato"] != "partita" or ctx["match"].has_result:
        return None, redirect(request, "/partita", m=player.matricola)
    return ctx, None


@router.get("/partita/andata")
def step_andata(request: Request, m: str = "", conn=Depends(get_conn)):
    ctx, err = _need_match(request, conn, m)
    if err:
        return err
    return render(request, "student/esito.html", fase="andata", etichette=ETICHETTE_PERSONALI,
                  andata=None, **ctx)


@router.get("/partita/ritorno")
def step_ritorno(request: Request, m: str = "", andata: str = "", conn=Depends(get_conn)):
    ctx, err = _need_match(request, conn, m)
    if err:
        return err
    if andata not in PERSONALI:
        return redirect(request, "/partita/andata", m=ctx["player"].matricola)
    return render(request, "student/esito.html", fase="ritorno", etichette=ETICHETTE_PERSONALI,
                  andata=andata, **ctx)


@router.get("/partita/riepilogo")
def riepilogo(request: Request, m: str = "", andata: str = "", ritorno: str = "", conn=Depends(get_conn)):
    ctx, err = _need_match(request, conn, m)
    if err:
        return err
    if andata not in PERSONALI or ritorno not in PERSONALI:
        return redirect(request, "/partita/andata", m=ctx["player"].matricola)
    lato = ctx["lato"]
    score = describe_score(to_canonical(andata, lato), to_canonical(ritorno, lato), lato)
    return render(request, "student/riepilogo.html", andata=andata, ritorno=ritorno, score_nuovo=score,
                  etichette=ETICHETTE_PERSONALI, **ctx)


@router.post("/partita/invia")
def invia(request: Request, m: str = Form(""), match_id: int = Form(...), andata: str = Form(""),
          ritorno: str = Form(""), conn=Depends(get_conn)):
    player, err = _player_or_error(request, conn, m)
    if err:
        return err
    try:
        T.submit_personal_result(conn, player.id, match_id, andata, ritorno, origine=_client(request))
    except T.ResultError as e:
        ctx = _context(request, conn, player)
        return render(request, "student/partita.html", status_code=409, etichette=ETICHETTE_PERSONALI,
                      errore=f"RST — risultato non registrato: {e}.", appena_inviato=False, **ctx)
    return redirect(request, "/partita", m=player.matricola, ok=1)
