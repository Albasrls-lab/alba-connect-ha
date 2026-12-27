#!/usr/bin/env python3
"""Alba – gli avvisi della casa in attesa su disco, finché il Centro eventi risponde che li ha registrati.
INSTALLATO E AGGIORNATO DALL'APP ALBA CONNECT: NON MODIFICARE.

  alba_coda.py manda <base64 di {"numero","tipo","stato","testo"}>   scrive l'avviso su disco e lo spedisce subito
  alba_coda.py giro                                                  ogni minuto e all'avvio: riparte se serve; stampa quanti sono in attesa

Lo lancia Home Assistant (shell_command). La spedizione la fa un processo a parte, il «postino», uno solo per volta: Home Assistant non aspetta.
Un avviso si toglie dal disco SOLO dopo la risposta «ok» del Centro eventi. Solo libreria standard di Python.
"""
import base64, fcntl, http.client, json, os, re, signal, sys, time
from pathlib import Path

CASA = Path(os.environ.get("ALBA_CODA", Path(__file__).resolve().parent / "coda"))
RISERVA = Path(os.environ.get("ALBA_CODA_RISERVA", "/dev/shm/alba_coda"))      # in memoria: solo se il disco è pieno o rotto
CENTRO = os.environ.get("ALBA_CENTRO", "10.88.0.1:8090")
PAUSE = [float(x) for x in os.environ.get("ALBA_PAUSE", "3,5,10,20,30,60").split(",")]    # l'ultima si ripete senza fine
ATTESA = 10                                    # secondi per una risposta, come prima
EMERGENZE = ("fumo", "co", "aiuto")            # si spediscono prima di tutto il resto


# ---- le ore: l'orologio della casa può essere sbagliato o cambiare ----
def accensione():
    """(quale accensione della macchina, secondi da allora): un conto che non dipende dall'ora."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip(), time.clock_gettime(time.CLOCK_BOOTTIME)
    except (OSError, AttributeError):
        return os.environ.get("ALBA_BOOT", ""), time.monotonic()


def secondi_fa(a):
    """Quanti secondi fa è successo; None se non si può sapere (macchina riaccesa con l'ora sbagliata)."""
    boot, da = accensione()
    if boot and a.get("boot") == boot:
        return max(da - a["da"], 0)
    d = time.time() - a["ora"]
    return d if d >= 0 else None


# ---- la coda ----
def serratura(nome, attesa=0.0):
    """File bloccato (si libera da solo se il processo muore), oppure None."""
    for cartella in (CASA, RISERVA):
        try:
            cartella.mkdir(parents=True, exist_ok=True)
            f = open(cartella / nome, "a")
        except OSError:
            continue
        fine = time.monotonic() + attesa
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return f
            except OSError:
                if time.monotonic() >= fine:
                    f.close()
                    return None
                time.sleep(0.02)
    return None


def in_attesa():
    """I file in attesa: prima le emergenze, poi nell'ordine in cui sono successi."""
    out = []
    for cartella in (CASA, RISERVA):
        try:
            out += [p for p in cartella.iterdir() if p.suffix == ".json"]
        except OSError:
            pass
    return sorted(out, key=lambda p: p.name)


def scrivi(a):
    """L'avviso su disco, per intero o niente (file provvisorio, fsync, nome definitivo). OSError se non si può né su disco né in memoria."""
    s = serratura(".ordine", 2)
    try:
        ultimo = max([int(p.name.split("-")[1]) for p in in_attesa() if re.match(r"\d-\d+-", p.name)], default=0)
        nome = f"{0 if a['tipo'] in EMERGENZE else 1}-{ultimo + 1:09d}-{a['numero']}.json"
        errore = OSError("nessuna cartella")
        for cartella in (CASA, RISERVA):
            tmp = cartella / (nome + ".tmp")
            try:
                cartella.mkdir(parents=True, exist_ok=True)
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(json.dumps(a, ensure_ascii=False))
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, cartella / nome)
            except OSError as ex:
                errore = ex
                try:
                    tmp.unlink()
                except OSError:
                    pass
                continue
            try:                               # anche il nome del file deve resistere a una mancanza di corrente
                d = os.open(cartella, os.O_RDONLY)
                os.fsync(d)
                os.close(d)
            except OSError:
                pass
            return
        raise errore
    finally:
        if s:
            s.close()


# ---- il postino ----
class TempoScaduto(Exception):
    pass


def _sveglia(*_):
    raise TempoScaduto


def spedisci(con, a):
    """Un avviso. True = il Centro eventi l'ha registrato; altrimenti lo stato HTTP."""
    fa = secondi_fa(a)
    corpo = {"tipo": a["tipo"], "stato": a["stato"], "testo": a["testo"], "numero": a["numero"], "fa": None if fa is None else round(fa, 1)}
    con.request("POST", "/v1/evento", body=json.dumps(corpo, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    r = con.getresponse()
    dati = r.read(4096)
    try:
        ok = r.status == 200 and json.loads(dati).get("ok") is True
    except (ValueError, AttributeError):
        ok = False
    return True if ok else r.status


def giro_di_posta():
    """Prova a spedire tutto. Dopo ogni avviso si riguarda la coda: un'emergenza appena arrivata passa davanti."""
    provati, fermi = set(), set()              # fermi: tipi con un avviso non preso; quelli dopo aspettano («rientrato» mai prima di «iniziato»)
    con = http.client.HTTPConnection(CENTRO, timeout=ATTESA)
    try:
        while True:
            p = next((p for p in in_attesa() if p not in provati), None)
            if not p:
                return
            provati.add(p)
            try:
                a = json.loads(p.read_text(encoding="utf-8"))
                tipo = a["tipo"]
            except (OSError, ValueError, KeyError, TypeError):
                continue                       # illeggibile: resta lì e si vede fra i non consegnati
            if tipo in fermi:
                continue
            signal.alarm(ATTESA * 2)           # nemmeno una risposta che gocciola può bloccare gli altri
            esito = spedisci(con, a)
            signal.alarm(0)
            if esito is True:
                p.unlink()
            elif esito == 403:                 # la casa non è (ancora) seguita: vale per tutti, si riprova al prossimo giro
                return
            else:
                fermi.add(tipo)
    except (OSError, http.client.HTTPException, TempoScaduto):
        return                                 # senza rete: si riprova al prossimo giro
    finally:
        signal.alarm(0)
        con.close()


def postino():
    """Riprova finché la coda è vuota. Uno solo per volta."""
    signal.signal(signal.SIGALRM, _sveglia)
    while in_attesa():
        s = serratura(".postino")
        if not s:
            return                             # ce n'è già uno: vede da solo i file nuovi
        n = 0
        while in_attesa():
            visti = set(in_attesa())
            try:
                giro_di_posta()
            except Exception:                  # il postino non si ferma mai per un avviso strano
                pass
            if not in_attesa():
                break
            fine = time.monotonic() + PAUSE[min(n, len(PAUSE) - 1)]
            n += 1
            while time.monotonic() < fine:
                if set(in_attesa()) - visti:   # un avviso nuovo non aspetta la pausa degli altri
                    n = 0
                    break
                time.sleep(0.5)
        s.close()                              # poi si riguarda: un avviso scritto proprio adesso non resta indietro


def manda_il_postino():
    """Fa partire il postino staccato da Home Assistant."""
    try:
        if os.fork():
            return
    except OSError:                            # niente memoria per un altro processo: un tentativo da qui, poi ci pensa il giro del minuto
        signal.signal(signal.SIGALRM, _sveglia)
        giro_di_posta()
        return
    try:
        os.setsid()
        nulla = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(nulla, fd)
        postino()
    finally:
        os._exit(0)


def manda(testo):
    d = json.loads(base64.b64decode(testo))
    boot, da = accensione()
    pulito = lambda k, n: re.sub(r"[\x00-\x1f\x7f]", " ", str(d.get(k) or "")).strip()[:n]
    a = dict(numero=re.sub(r"[^A-Za-z0-9-]", "", str(d["numero"]))[:60], tipo=pulito("tipo", 40), stato=pulito("stato", 10) or "attivo", testo=pulito("testo", 200),
             ora=time.time(), boot=boot, da=da)
    if not a["numero"] or not a["tipo"]:
        raise ValueError("avviso senza numero o tipo")
    scrivi(a)
    manda_il_postino()


def giro():
    f = in_attesa()
    dal = None
    for p in f:
        try:
            t = json.loads(p.read_text(encoding="utf-8"))["ora"]
            dal = t if dal is None else min(dal, t)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    print(json.dumps({"n": len(f), "dal": int(dal or 0)}), flush=True)
    if f:
        manda_il_postino()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "manda":
        manda(sys.argv[2])
    elif sys.argv[1:] == ["giro"]:
        giro()
    else:
        sys.exit(__doc__)
