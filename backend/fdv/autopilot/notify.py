"""Avis à l'utilisateur : gardés dans le logiciel, et montrés par Windows quand la fenêtre est fermée."""
import os
import subprocess
import time

from .. import config
from . import store

# Le texte passe par des variables d'environnement : un titre de vidéo ne peut jamais devenir une commande.
_TOAST = """[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1)
$t=$x.GetElementsByTagName('text');[void]$t.Item(0).AppendChild($x.CreateTextNode($env:FDV_T));[void]$t.Item(1).AppendChild($x.CreateTextNode($env:FDV_B))
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show([Windows.UI.Notifications.ToastNotification]::new($x))"""


def send(level, title, body="", link=""):
    """level : info | attention | erreur. Le même avis n'est pas répété dans les six heures."""
    if store.one("SELECT id FROM ap_notes WHERE title=? AND body=? AND at>?", title, body, time.time() - 6 * 3600):
        return
    store.add("notes", at=time.time(), level=level, title=title, body=body, link=link)
    if config.WINDOWS and store.settings()["notify"]:
        try:
            subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _TOAST], env={**os.environ, "FDV_T": f"FDV Studio : {title}"[:120], "FDV_B": body[:220]},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **config.NO_WINDOW)
        except OSError:
            pass
