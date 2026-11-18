"""Area admin protetta da password."""

from __future__ import annotations

import asyncio
import sqlite3

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response

from .. import tournament as T
from ..auth import COOKIE, DURATA, check_password, is_admin, make_token, require_admin
from ..main import get_conn, redirect, render

router = APIRouter(prefix="/admin")
protected = [Depends(require_admin)]

MESSAGGI = {
    "creato": ("ok", "Round generato."),
    "gia_generato": ("warn", "Quel round era già stato generato: nessuna modifica."),
    "round_aperto": ("warn", "C'è già un round aperto: chiudilo prima di generarne un altro."),
    "torneo_concluso": ("ok", "FIN — torneo concluso: tutti i round sono stati giocati."),
    "pochi_giocatori": ("err", "Servono almeno 2 giocatori attivi."),
    "numero_errato": ("err", "Numero di round non valido."),
    "salvato": ("ok", "Risultato salvato."),
    "cancellato": ("ok", "Risultato cancellato."),
    "aggiornato": ("ok", "Giocatore aggiornato."),
    "presenza": ("ok", "Presenza aggiornata."),
    "checkin_chiuso": ("err", "Il torneo è già iniziato: la presenza non si può più modificare."),
    "chiuso": ("ok", "Round chiuso."),
    "backup": ("ok", "Backup creato."),
    "backup_err": ("err", "Round chiuso, ma il backup è FALLITO: controlla la cartella dei backup."),
    "reset_torneo": ("ok", "Torneo azzerato: giocatori mantenuti (tutti di nuovo attivi). Backup salvato prima del reset."),
    "reset_tutto": ("ok", "Tutto cancellato, giocatori compresi. Backup salvato prima del reset."),
    "reset_conferma": ("err", "Reset annullato: per confermare scrivi RESET (maiuscolo) nel campo."),
    "reset_backup_err": ("err", "Reset annullato: non è stato possibile fare il backup, quindi non è stato cancellato nulla."),
}


def _settings(request: Request):
    return request.app.state.settings


def _msg(code: str | None):
    return MESSAGGI.get(code or "")


# --------------------------------------------------------------------------- login

@router.get("/login")
def login_form(request: Request):
    if is_admin(request):
        return redirect(request, "/admin")
    return render(request, "admin/login.html")


@router.post("/login")
async def login(request: Request, password: str = Form("")):
    s = _settings(request)
    if not check_password(s.admin_password, password):
        await asyncio.sleep(0.7)  # rallenta i tentativi a raffica
        return render(request, "admin/login.html", status_code=401, errore="Password errata.")
    resp = redirect(request, "/admin")
    resp.set_cookie(COOKIE, make_token(s.secret_key), max_age=DURATA, httponly=True, samesite="strict",
                    secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
                    path=(s.root_path or "") + "/admin")
    return resp


@router.post("/logout")
def logout(request: Request):
    resp = redirect(request, "/admin/login")
    resp.delete_cookie(COOKIE, path=(_settings(request).root_path or "") + "/admin")
    return resp


# --------------------------------------------------------------------------- dashboard e round

@router.get("", dependencies=protected)
def dashboard(request: Request, msg: str | None = None, conn=Depends(get_conn)):
    s = _settings(request)
    numero = T.open_round(conn)
    last = T.last_round(conn)
    mostrato = numero or last or None
    players = T.get_players(conn)
    labels, _ = T.labels(players)
    matches = T.round_matches(conn, mostrato) if mostrato else []
    classifica = T.standings(conn, players)
    return render(
        request, "admin/dashboard.html", msg=_msg(msg), numero=numero, last=last, mostrato=mostrato,
        num_rounds=T.planned_rounds(conn, s.num_rounds), rounds_forzati=bool(s.num_rounds),
        rounds_fissati=T.rounds_fixed(conn), matches=matches, labels=labels,
        mancanti=sum(1 for m in matches if not m.is_bye and not m.has_result),
        n_attivi=sum(1 for p in players if not p.ritirato), n_giocatori=len(players),
        classifica=classifica, players={p.id: p for p in players}, rounds=T.list_rounds(conn),
        podio=T.podio(conn, s.num_rounds, classifica),
        checkin=last == 0, presenti=T.checkin_counts(conn)[0],
    )


@router.post("/podio", dependencies=protected)
def svela_podio(request: Request, passo: int = Form(...), conn=Depends(get_conn)):
    T.svela_prossimo(conn, passo, _settings(request).num_rounds)
    return redirect(request, "/admin")


@router.post("/round/genera", dependencies=protected)
def genera(request: Request, numero: int = Form(...), conferma: int = Form(0), conn=Depends(get_conn)):
    if numero == 1 and not conferma and not T.torneo_iniziato(conn):
        presenti, iscritti = T.checkin_counts(conn)
        if presenti < iscritti:   # qualcuno non ha confermato: chiedi prima di escluderlo
            return render(request, "admin/conferma_generazione.html", presenti=presenti,
                          assenti=iscritti - presenti, iscritti=iscritti)
    out = T.generate_round(conn, numero, _settings(request).num_rounds)
    return redirect(request, "/admin", msg=out.status)


@router.post("/round/chiudi", dependencies=protected)
def chiudi(request: Request, numero: int = Form(...), conferma: int = Form(0), conn=Depends(get_conn)):
    s = _settings(request)
    mancanti = T.missing_results(conn, numero)
    totale = T.planned_rounds(conn, s.num_rounds)
    if mancanti and not conferma and T.open_round(conn) == numero:
        return render(request, "admin/conferma_chiusura.html", numero=numero, mancanti=mancanti,
                      ultimo=numero >= totale)
    out = T.close_and_generate(conn, numero, s.num_rounds, s.backup_dir)
    if out.backup_error:
        code = "backup_err"
    elif out.generato is not None:
        code = out.generato.status
    elif out.chiuso and numero >= totale:
        code = "torneo_concluso"
    else:
        code = "chiuso"
    return redirect(request, "/admin", msg=code)


@router.post("/backup", dependencies=protected)
def backup(request: Request, conn=Depends(get_conn)):
    T.backup_db(conn, _settings(request).backup_dir, "manuale")
    return redirect(request, "/admin", msg="backup")


@router.post("/reset", dependencies=protected)
def reset(request: Request, modo: str = Form("torneo"), conferma: str = Form(""), conn=Depends(get_conn)):
    if conferma.strip() != "RESET" or modo not in ("torneo", "tutto"):
        return redirect(request, "/admin", msg="reset_conferma")
    try:
        T.reset(conn, _settings(request).backup_dir, tieni_giocatori=(modo == "torneo"))
    except (OSError, sqlite3.Error):
        return redirect(request, "/admin", msg="reset_backup_err")
    return redirect(request, "/admin", msg=f"reset_{modo}")


@router.get("/round/{numero}", dependencies=protected)
def round_page(request: Request, numero: int, msg: str | None = None, conn=Depends(get_conn)):
    players = T.get_players(conn)
    labels, _ = T.labels(players)
    stato = conn.execute("SELECT stato FROM rounds WHERE numero = ?", (numero,)).fetchone()
    return render(request, "admin/round.html", msg=_msg(msg), numero=numero,
                  stato=stato["stato"] if stato else None, matches=T.round_matches(conn, numero),
                  labels=labels, rounds=T.list_rounds(conn))


@router.get("/sfida/{match_id}", dependencies=protected)
def sfida(request: Request, match_id: int, conn=Depends(get_conn)):
    row = conn.execute("SELECT round FROM matches WHERE id = ?", (match_id,)).fetchone()
    if row is None:
        return redirect(request, "/admin")
    match = next(m for m in T.round_matches(conn, row["round"]) if m.id == match_id)
    labels, _ = T.labels(T.get_players(conn))
    return render(request, "admin/sfida.html", m=match, labels=labels, storico=T.result_history(conn, match_id))


@router.post("/sfida/{match_id}", dependencies=protected)
def salva_sfida(request: Request, match_id: int, andata: str = Form(""), ritorno: str = Form(""),
                azione: str = Form("salva"), torna: str = Form(""), conn=Depends(get_conn)):
    row = conn.execute("SELECT round FROM matches WHERE id = ?", (match_id,)).fetchone()
    if row is None:
        return redirect(request, "/admin")
    if azione == "cancella":
        T.delete_result(conn, match_id, origine="admin")
        code = "cancellato"
    else:
        try:
            T.save_result(conn, match_id, andata, ritorno, "admin", origine="admin")
            code = "salvato"
        except T.ResultError:
            code = None
    if torna == "sfida":
        return redirect(request, f"/admin/sfida/{match_id}")
    return redirect(request, f"/admin/round/{row['round']}", msg=code)


# --------------------------------------------------------------------------- giocatori

def _players_page(request, conn, **ctx):
    players = T.get_players(conn, include_esclusi=True)
    presenti, iscritti = T.checkin_counts(conn)
    return render(request, "admin/giocatori.html", players=players, presenti=presenti, iscritti=iscritti,
                  torneo_iniziato=T.torneo_iniziato(conn), **ctx)


@router.get("/giocatori", dependencies=protected)
def giocatori(request: Request, msg: str | None = None, conn=Depends(get_conn)):
    return _players_page(request, conn, msg=_msg(msg))


@router.post("/giocatori/{player_id}/ritiro", dependencies=protected)
def ritiro(request: Request, player_id: int, ritirato: int = Form(...), conn=Depends(get_conn)):
    T.set_ritirato(conn, player_id, bool(ritirato))
    return redirect(request, "/admin/giocatori", msg="aggiornato")


@router.post("/giocatori/{player_id}/presenza", dependencies=protected)
def presenza(request: Request, player_id: int, presente: int = Form(...), conn=Depends(get_conn)):
    try:
        T.set_presente(conn, player_id, bool(presente))
    except T.CheckinError:
        return redirect(request, "/admin/giocatori", msg="checkin_chiuso")
    return redirect(request, "/admin/giocatori", msg="presenza")


@router.post("/giocatori/presenti-tutti", dependencies=protected)
def presenti_tutti(request: Request, conn=Depends(get_conn)):
    try:
        T.set_tutti_presenti(conn)
    except T.CheckinError:
        return redirect(request, "/admin/giocatori", msg="checkin_chiuso")
    return redirect(request, "/admin/giocatori", msg="presenza")


@router.post("/giocatori/import", dependencies=protected)
async def importa(request: Request, file: UploadFile | None = File(None), testo: str = Form(""),
                  conn=Depends(get_conn)):
    raw = b""
    if file is not None and file.filename:
        raw = await file.read()
    text = raw.decode("utf-8-sig", errors="replace") if raw else testo
    if not text.strip():
        return _players_page(request, conn, msg=("err", "Nessun file o testo da importare."))
    report = T.import_players_csv(conn, text)
    if report.errori and report.errori[0][0] == 0:
        msg = ("err", f"Import annullato: {report.errori[0][1]}.")
        report = None
    elif report.errori:
        msg = ("err", f"Import annullato: {len(report.errori)} righe con errori. Nessun giocatore importato.")
    else:
        msg = ("ok", f"Importati {report.importati} giocatori"
                     + (f", {len(report.gia_presenti)} già presenti (saltati)" if report.gia_presenti else "") + ".")
    return _players_page(request, conn, msg=msg, report=report)


# --------------------------------------------------------------------------- export

def _csv_response(content: str, filename: str) -> Response:
    return Response(content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/export/risultati.csv", dependencies=protected)
def export_risultati(conn=Depends(get_conn)):
    return _csv_response(T.export_results_csv(conn), "risultati.csv")


@router.get("/export/classifica.csv", dependencies=protected)
def export_classifica(conn=Depends(get_conn)):
    return _csv_response(T.export_standings_csv(conn), "classifica.csv")


@router.get("/export/bonus.csv", dependencies=protected)
def export_bonus(conn=Depends(get_conn)):
    return _csv_response(T.export_bonus_csv(conn), "bonus.csv")
