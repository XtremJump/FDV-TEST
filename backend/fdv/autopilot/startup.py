"""Démarrage avec Windows et travail en arrière-plan, fenêtre fermée."""
import subprocess
import sys
import time
from pathlib import Path

from .. import config
from ..jobs import UserError
from . import store

KEY, NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "FDV Studio"
quitting = False          # demandé par « Quitter » ou par une mise à jour
touched = 0.0             # dernière demande d'une interface ouverte


def autostart(on: bool):
    """Une entrée « Démarrage » de l'utilisateur, sans droits d'administrateur, visible dans le Gestionnaire des tâches."""
    if not config.WINDOWS:
        if on:
            raise UserError("Le démarrage automatique n'existe que sous Windows.")
        return
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        if on:
            py = Path(sys.executable).with_name("pythonw.exe")
            run = Path(__file__).resolve().parents[2] / "demarrer.py"
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline([str(py), str(run), "--fond"]))
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass


def stay() -> bool:
    """Fenêtre fermée : faut-il continuer ? Oui si l'Autopilot est en marche, ou si une publication est prévue."""
    if quitting:
        return False
    if time.time() - touched < 12:       # une autre fenêtre est encore ouverte
        return True
    s = store.settings()
    return s["background"] and (s["on"] or bool(store.one("SELECT id FROM ap_posts WHERE status IN('programmee','envoi','traitement')")))
