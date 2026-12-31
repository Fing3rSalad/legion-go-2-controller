import { useEffect, useState } from "react";

type Locale = "en" | "fr" | "de" | "es";
type Translations = readonly [english: string, french: string, german: string, spanish: string];
const index = { en: 0, fr: 1, de: 2, es: 3 } as const;

const catalog = {
  updateVersion: ["Version", "Version", "Version", "Versión"],
  updateCurrent: ["Up to date", "À jour", "Aktuell", "Al día"],
  updateAvailable: ["New version available", "Nouvelle version disponible", "Neue Version verfügbar", "Nueva versión disponible"],
  updateChecking: ["Checking…", "Vérification…", "Suche nach Updates…", "Comprobando…"],
  updateRetry: ["Retry check", "Réessayer la vérification", "Erneut prüfen", "Volver a comprobar"],
  updateNotes: ["Release notes", "Notes de mise à jour", "Versionshinweise", "Notas de la versión"],
  updateNoNotes: ["No release notes provided.", "Aucune note pour cette version.", "Keine Versionshinweise verfügbar.", "No hay notas para esta versión."],
  updateClose: ["Close", "Fermer", "Schließen", "Cerrar"],
  updateDownload: ["Download", "Télécharger", "Herunterladen", "Descargar"],
  updateDownloading: ["Downloading…", "Téléchargement…", "Wird heruntergeladen…", "Descargando…"],
  updateConfirm: ["Download the ZIP to {path}? Then install it from Decky Loader’s developer settings.", "Télécharger le ZIP dans {path} ? Installe-le ensuite depuis les réglages développeur de Decky Loader.", "ZIP unter {path} speichern? Installiere sie anschließend über die Entwicklereinstellungen von Decky Loader.", "¿Descargar el ZIP en {path}? Instálalo después desde los ajustes de desarrollador de Decky Loader."],
  updateSaved: ["Verified ZIP at {path}. Install via Decky Loader → Developer.", "ZIP vérifié dans {path}. Installe-le via Decky Loader → Développeur.", "ZIP geprüft unter {path}. Installation über Decky Loader → Entwickler.", "ZIP verificado en {path}. Instálalo desde Decky Loader → Desarrollador."],
  updateConflict: ["Different file at {path}. File kept.", "Un fichier différent existe déjà dans {path}. Fichier conservé.", "Andere Datei unter {path}. Datei beibehalten.", "Ya existe otro archivo en {path}. Se ha conservado."],
  updateFailed: ["Update failed. Try again later.", "Échec de la mise à jour. Réessaie plus tard.", "Update fehlgeschlagen. Versuche es später erneut.", "Error de actualización. Inténtalo más tarde."],
  reapplyNativeGyro: ["Reapply gyro setting", "Réappliquer le réglage gyro", "Gyro-Einstellung erneut anwenden", "Volver a aplicar el ajuste del giroscopio"],
  useGameProfile: ["Use a game profile", "Utiliser un profil de jeu", "Spielprofil verwenden", "Usar un perfil de juego"],
  disableCpuBoost: ["Disable CPU Boost", "Désactiver le Boost CPU", "CPU-Boost deaktivieren", "Desactivar CPU Boost"],
  batteryProtection: ["Battery protection", "Protection de la batterie", "Akkuschutz", "Protección de la batería"],
  batteryProtectionLimit: ["Limits charging to 80%.", "Limite la charge à 80 %.", "Begrenzt den Ladestand auf 80 %.", "Limita la carga al 80 %."],
  batteryProtectionFailed: ["Could not confirm the charge limit.", "Impossible de confirmer la limite de charge.", "Das Ladelimit konnte nicht bestätigt werden.", "No se pudo confirmar el límite de carga."],
  moduleCpuBoost: ["CPU Boost control", "Gestion du Boost CPU", "CPU-Boost-Steuerung", "Control de CPU Boost"],
  moduleCpuHandoff: ["Returning CPU Boost control to OpenGamepadUI…", "Restitution du Boost CPU à OpenGamepadUI…", "CPU-Boost-Steuerung wird an OpenGamepadUI zurückgegeben …", "Devolviendo a OpenGamepadUI el control de CPU Boost…"],
  gameCpuOgui: ["CPU Boost requires the OpenGamepadUI extension.", "Le Boost CPU nécessite l’extension OpenGamepadUI.", "Der CPU-Boost benötigt die OpenGamepadUI-Erweiterung.", "CPU Boost requiere la extensión de OpenGamepadUI."],
  gameCpuFailed: ["Could not verify CPU Boost. See diagnostics.", "État du Boost CPU non confirmé. Consulte le diagnostic.", "CPU-Boost konnte nicht bestätigt werden. Siehe Diagnose.", "No se pudo verificar CPU Boost. Consulta el diagnóstico."],
  cpuDirect: ["Direct control via Linux", "Contrôle direct via Linux", "Direkte Steuerung über Linux", "Control directo mediante Linux"],
  cpuUnavailable: ["CPU Boost control unavailable", "Réglage du Boost CPU indisponible", "CPU-Boost-Steuerung nicht verfügbar", "Control de CPU Boost no disponible"],
  oguiToggle: ["OpenGamepadUI (OGUI) in Game Mode", "OpenGamepadUI (OGUI) en mode Jeu", "OpenGamepadUI (OGUI) im Spielmodus", "OpenGamepadUI (OGUI) en modo Juego"],
  oguiTooltip: [
    "Turn OpenGamepadUI (OGUI) on or off in Game Mode.\n\nTurning off OGUI reduces background CPU and memory usage while keeping all plugin features available. The plugin then manages the controller and CPU Boost directly.\n\nLenovo performance profiles and Steam’s power settings remain available.\n\nRestart your device to apply this change.",
    "Active ou désactive OpenGamepadUI (OGUI) en mode Jeu.\n\nDésactiver OGUI réduit la consommation CPU et mémoire en arrière-plan, tout en conservant toutes les fonctionnalités du plugin. La gestion du contrôleur et du CPU Boost est alors assurée directement par le plugin.\n\nLes profils de performance Lenovo et les réglages de puissance de Steam restent disponibles.\n\nUn redémarrage de la console est nécessaire pour appliquer cette modification.",
    "Schaltet OpenGamepadUI (OGUI) im Spielmodus ein oder aus.\n\nWenn du OGUI deaktivierst, sinken die CPU-Auslastung und der Arbeitsspeicherverbrauch im Hintergrund. Alle Funktionen des Plugins bleiben verfügbar. Das Plugin übernimmt dann direkt die Steuerung des Controllers und des CPU-Boosts.\n\nDie Leistungsprofile von Lenovo und die Energieeinstellungen von Steam bleiben verfügbar.\n\nStarte dein Gerät neu, damit die Änderung wirksam wird.",
    "Activa o desactiva OpenGamepadUI (OGUI) en modo Juego.\n\nDesactivar OGUI reduce el uso de CPU y memoria en segundo plano y mantiene disponibles todas las funciones del plugin. El plugin pasa a gestionar directamente el mando y el CPU Boost.\n\nLos perfiles de rendimiento de Lenovo y los ajustes de potencia de Steam siguen disponibles.\n\nEs necesario reiniciar la consola para aplicar este cambio.",
  ],
  oguiPending: [
    "Restart the console to apply this change. Toggle again to cancel.",
    "Redémarre la console pour appliquer ce changement. Bascule à nouveau pour annuler.",
    "Starte die Konsole neu, um die Änderung anzuwenden. Zum Abbrechen erneut umschalten.",
    "Reinicia la consola para aplicar el cambio. Vuelve a pulsar para cancelarlo.",
  ],
  gameProfileAmbiguous: [
    "Multiple games are running. Close the other games to edit controller settings.",
    "Plusieurs jeux sont ouverts. Ferme les autres jeux pour modifier les réglages de la manette.",
    "Mehrere Spiele laufen. Schließe die anderen Spiele, um die Controller-Einstellungen zu ändern.",
    "Hay varios juegos abiertos. Cierra los demás juegos para cambiar los ajustes del mando.",
  ],
  profileControllerUnavailable: ["The controller needs the OpenGamepadUI extension.", "La sélection de manette nécessite l’extension OpenGamepadUI.", "Die Controller-Auswahl benötigt die OpenGamepadUI-Erweiterung.", "La selección de mando requiere la extensión de OpenGamepadUI."],
  profileApplyFailed: ["Could not apply the game profile.", "Impossible d’appliquer le profil du jeu.", "Das Spielprofil konnte nicht angewendet werden.", "No se pudo aplicar el perfil del juego."],
  default: ["Default", "Défaut", "Standard", "Predeterminado"],
  buttonDefault: ["Default", "Par défaut", "Standard", "Predeterminado"],
  right: ["Right", "Droite", "Rechts", "Derecho"],
  left: ["Left", "Gauche", "Links", "Izquierdo"],
  controllerBattery: ["Controller batteries", "Batterie des contrôleurs", "Controller-Akkus", "Batería de los mandos"],
  both: ["Both", "Les deux", "Beide", "Ambos"],
  insert: ["Insert", "Inser", "Einfg", "Insertar"],
  end: ["End", "Fin (End)", "Ende", "Fin"],
  escape: ["Esc", "Échap", "Esc", "Esc"],
  tab: ["Tab", "Tab", "Tab", "Tab"],
  enter: ["Enter", "Entrée", "Eingabe", "Intro"],
  mouseLeft: ["Left mouse click", "Clic gauche", "Linksklick", "Clic izquierdo"],
  mouseRight: ["Right mouse click", "Clic droit", "Rechtsklick", "Clic derecho"],
  mouseMiddle: ["Middle mouse click", "Clic milieu", "Mittelklick", "Clic central"],
  steamKeyboard: ["Steam keyboard", "Clavier Steam", "Steam-Tastatur", "Teclado de Steam"],
  virtualController: ["Virtual controller", "Manette virtuelle", "Virtueller Controller", "Mando virtual"],
  directController: ["Direct control via InputPlumber", "Contrôle direct via InputPlumber",
    "Direkte Steuerung über InputPlumber", "Control directo mediante InputPlumber"],
  directControllerFailed: [
    "Could not switch controllers. Check the connection and turn off FPS mode.",
    "Changement de manette impossible. Vérifie la connexion et désactive le mode FPS.",
    "Controller-Wechsel fehlgeschlagen. Prüfe die Verbindung und deaktiviere den FPS-Modus.",
    "No se pudo cambiar de mando. Comprueba la conexión y desactiva el modo FPS.",
  ],
  defaultController: ["Default controller", "Manette par défaut", "Standard-Controller", "Mando predeterminado"],
  activeController: ["Active controller", "Manette active", "Aktiver Controller", "Mando activo"],
  controllerApplying: ["Changing controller…", "Application de la manette…", "Controller wird gewechselt …", "Cambiando de mando…"],
  controllerMissing: ["Controller not detected", "Manette non détectée", "Controller nicht erkannt", "No se detecta el mando"],
  detecting: ["Detecting…", "Détection…", "Suche läuft …", "Detectando…"],
  chooseSteamDeck: ["Select Steam Deck", "Choisir Steam Deck", "Steam Deck auswählen", "Elegir Steam Deck"],
  oguiChecking: ["Checking the OGUI extension…", "Détection de l’extension OGUI…", "OGUI-Erweiterung wird gesucht …", "Buscando la extensión de OGUI…"],
  oguiMissing: [
    "Use OGUI to change controllers or install the extension to switch here.",
    "Change de manette dans OGUI ou installe l’extension pour le faire ici.",
    "Wechsle den Controller in OGUI oder installiere die Erweiterung, um ihn hier zu wechseln.",
    "Cambia de mando en OGUI o instala la extensión para hacerlo aquí.",
  ],
  oguiUpdate: [
    "An update is available for the OGUI extension.",
    "Une mise à jour de l’extension OGUI est disponible.",
    "Für die OGUI-Erweiterung ist ein Update verfügbar.",
    "Hay una actualización disponible para la extensión de OGUI.",
  ],
  oguiWaiting: [
    "Extension installed. Restart Steam to load it.",
    "Extension installée. Relance Steam pour la charger.",
    "Erweiterung installiert. Starte Steam neu, um sie zu laden.",
    "Extensión instalada. Reinicia Steam para cargarla.",
  ],
  oguiUnavailable: [
    "Extension status unavailable. You can change controllers in OGUI.",
    "État de l’extension indisponible. Tu peux changer de manette dans OGUI.",
    "Der Status der Erweiterung ist nicht verfügbar. Du kannst den Controller in OGUI wechseln.",
    "No se puede consultar el estado de la extensión. Puedes cambiar de mando en OGUI.",
  ],
  installOgui: ["Install OGUI extension", "Installer l’extension OGUI", "OGUI-Erweiterung installieren", "Instalar la extensión de OGUI"],
  updateOgui: ["Update OGUI extension", "Mettre à jour l’extension OGUI", "OGUI-Erweiterung aktualisieren", "Actualizar la extensión de OGUI"],
  restartSteam: ["Restart Steam", "Relancer Steam", "Steam neu starten", "Reiniciar Steam"],
  steamFilterUnverified: [
    "Could not verify the Steam controller filter.",
    "Impossible de vérifier le filtre des manettes Steam.",
    "Der Steam-Controllerfilter konnte nicht überprüft werden.",
    "No se pudo verificar el filtro de mandos de Steam.",
  ],
  restartConfirm: [
    "Steam and any open games will close. Steam will then return to Gaming Mode.",
    "Steam et les jeux ouverts vont se fermer. Steam reviendra ensuite en mode Jeu.",
    "Steam und laufende Spiele werden geschlossen. Danach startet Steam wieder im Spielmodus.",
    "Steam y los juegos abiertos se cerrarán. Después, Steam volverá al modo Juego.",
  ],
  cancel: ["Cancel", "Annuler", "Abbrechen", "Cancelar"],
  gyro: ["Gyroscope", "Gyroscope", "Gyroskop", "Giroscopio"],
  relayRestart: ["Restart gyro relay", "Relancer le relais", "Gyro-Weiterleitung neu starten", "Reiniciar el relé del giroscopio"],
  extraButtons: ["Additional buttons", "Boutons supplémentaires", "Zusatztasten", "Botones adicionales"],
  buttonUpper: ["upper", "haut", "oben", "superior"],
  buttonLower: ["lower", "bas", "unten", "inferior"],
  buttonAction: ["Action", "Action", "Aktion", "Acción"],
  applyingButtons: ["Applying button mappings…", "Application des affectations…", "Tastenbelegung wird angewendet …", "Aplicando las asignaciones…"],
  vibration: ["Vibration", "Vibrations", "Vibration", "Vibración"],
  modules: ["Modules", "Modules", "Module", "Módulos"],
  controllerSettings: ["Controller settings", "Réglages des contrôleurs", "Controller-Einstellungen", "Ajustes de los mandos"],
  systemSettings: ["System settings", "Réglages système", "Systemeinstellungen", "Ajustes del sistema"],
  modulesSelection: ["Module selection", "Sélection des modules", "Modulauswahl", "Selección de módulos"],
  vibrationUnavailable: ["Vibration settings are unavailable.", "Les réglages des vibrations sont indisponibles.", "Vibrationseinstellungen sind nicht verfügbar.", "Los ajustes de vibración no están disponibles."],
  diagnosticPrivacy: [
    "Saved locally. Review game IDs and recent messages before sharing.",
    "Fichier local. Vérifie les identifiants de jeux et les messages récents avant de le partager.",
    "Lokal gespeichert. Prüfe Spiel-IDs und aktuelle Meldungen vor dem Teilen.",
    "Archivo local. Revisa los identificadores de juegos y los mensajes recientes antes de compartirlo.",
  ],
  diagnosticSave: ["Save log to Downloads", "Placer un fichier de log dans Téléchargements", "Protokoll in Downloads speichern", "Guardar registro en Descargas"],
  diagnosticSaving: ["Saving log…", "Enregistrement du log…", "Protokoll wird gespeichert…", "Guardando el registro…"],
  diagnosticSaved: ["Saved to Downloads", "Enregistré dans Téléchargements", "In Downloads gespeichert", "Guardado en Descargas"],
  diagnosticSaveFailed: ["Could not save the report.", "Impossible d’enregistrer le rapport.", "Bericht konnte nicht gespeichert werden.", "No se pudo guardar el informe."],
  modulesHelp: [
    "Turning some modules off or back on may require restarting Steam. Global hardware settings such as vibration intensity and DPI retain the last value applied in the plugin.",
    "Désactiver ou réactiver certains modules peut nécessiter de relancer Steam. Les réglages matériels globaux, comme l’intensité des vibrations et le DPI, gardent la dernière valeur appliquée dans le plugin.",
    "Beim Aus- oder Einschalten mancher Module ist ein Steam-Neustart nötig. Globale Hardwareeinstellungen wie Vibrationsstärke und DPI behalten den zuletzt im Plugin angewendeten Wert.",
    "Al desactivar o volver a activar algunos módulos, puede ser necesario reiniciar Steam. Los ajustes globales de hardware, como la intensidad de la vibración y los DPI, conservan el último valor aplicado en el plugin.",
  ],
  moduleGyro: ["Gyro settings and tester", "Réglages et test du gyroscope", "Gyro-Einstellungen und Test", "Ajustes y prueba del giroscopio"],
  moduleRgb: ["Joystick RGB", "RGB des joysticks", "Joystick-RGB", "RGB de los joysticks"],
  overlayGuard: ["Steam overlay protection", "Protection overlay Steam", "Steam-Overlay-Schutz", "Protección de la interfaz de Steam"],
  overlayGuardHelp: [
    "With Steam Input off, keep Steam menu and Quick Access Menu inputs out of the game.",
    "Empêche le jeu de recevoir les commandes du menu Steam et du QAM quand Steam Input est désactivé.",
    "Bei deaktiviertem Steam Input gelangen Eingaben im Steam-Menü und Schnellzugriff nicht ins Spiel.",
    "Con Steam Input desactivado, evita que el juego reciba las pulsaciones del menú de Steam y del menú de acceso rápido.",
  ],
  overlayRestart: ["Protection interrupted · Restart relay", "Protection interrompue · Relancer le relais",
    "Schutz unterbrochen · Weiterleitung neu starten", "Protección interrumpida · Reiniciar el relé"],
  moduleFilter: ["Double input fix", "Correction des commandes doublées", "Doppelte Eingaben korrigieren", "Corrección de entradas duplicadas"],
  moduleFilterRestart: ["Takes effect after restarting Steam.", "Prend effet après la relance de Steam.", "Wird nach einem Steam-Neustart wirksam.", "Se aplica al reiniciar Steam."],
  moduleFilterScheduleFailed: [
    "Could not prepare the controller filter change. Try Restart Steam again.",
    "Impossible de préparer le changement du filtre. Réessaie avec Relancer Steam.",
    "Änderung des Controller-Filters konnte nicht vorbereitet werden. Versuche erneut, Steam neu zu starten.",
    "No se pudo preparar el cambio del filtro. Vuelve a intentar reiniciar Steam.",
  ],
  moduleProfiles: ["Per-game profiles", "Profils par jeu", "Spielprofile", "Perfiles por juego"],
  gyroDsu: ["DSU Gyro Server", "Serveur Gyro DSU", "DSU-Gyroserver", "Servidor de giroscopio DSU"],
  gyroDsuInstall: ["Install DSU server", "Installer le serveur DSU",
    "DSU-Server installieren", "Instalar el servidor DSU"],
  gyroDsuInstallFailed: ["Could not install the bundled DSU server.", "Impossible d’installer le serveur DSU intégré.",
    "Der integrierte DSU-Server konnte nicht installiert werden.", "No se pudo instalar el servidor DSU integrado."],
  gyroDsuStartFailed: ["Could not start the DSU server.", "Impossible de démarrer le serveur DSU.",
    "Der DSU-Server konnte nicht gestartet werden.", "No se pudo iniciar el servidor DSU."],
  gyroDsuPortBusy: ["UDP port 26760 is in use. Stop the other DSU server and try again.",
    "Le port UDP 26760 est occupé. Arrête l’autre serveur DSU et réessaie.",
    "UDP-Port 26760 ist belegt. Beende den anderen DSU-Server und versuche es erneut.",
    "El puerto UDP 26760 está ocupado. Detén el otro servidor DSU y vuelve a intentarlo."],
  gyroDsuRight: ["Uses the right gyro.", "Utilise le gyro droit.", "Verwendet den rechten Gyro.", "Usa el giroscopio derecho."],
  gyroDsuBlocked: ["Unavailable while Left is selected.", "Indisponible quand Gauche est sélectionné.",
    "Bei Auswahl von Links nicht verfügbar.", "No disponible mientras esté seleccionado Izquierda."],
  gyroDsuRightUnavailable: ["Right gyro unavailable.", "Gyro droit indisponible.",
    "Rechter Gyro nicht verfügbar.", "Giroscopio derecho no disponible."],
  vibrationIntensity: ["Controller intensity", "Intensité des manettes", "Controller-Intensität", "Intensidad de los mandos"],
  vibrationOff: ["Off", "Désactivée", "Aus", "Desactivada"],
  vibrationLow: ["Low", "Faible", "Niedrig", "Baja"],
  vibrationMedium: ["Medium", "Moyenne", "Mittel", "Media"],
  vibrationHigh: ["High", "Forte", "Hoch", "Alta"],
  vibrationTest: ["Test vibration", "Tester les vibrations", "Vibration testen", "Probar vibración"],
  vibrationTouchpad: ["Touchpad haptics", "Retour haptique du pavé tactile", "Touchpad-Haptik", "Respuesta háptica del panel táctil"],
  fpsMouse: ["FPS mouse mode", "Mode souris (FPS)", "FPS-Mausmodus", "Modo ratón (FPS)"],
  fpsMouseDpi: ["Sensitivity", "Sensibilité", "Empfindlichkeit", "Sensibilidad"],
  fpsMouseWaiting: ["Waiting for the right controller.", "En attente de la manette droite.",
    "Warte auf den rechten Controller.", "Esperando al mando derecho."],
  fpsMouseHint: ["Applies when the right controller’s FPS switch is on.",
    "S’applique quand le commutateur FPS de la manette droite est activé.",
    "Gilt bei aktiviertem FPS-Schalter am rechten Controller.",
    "Se aplica al activar el interruptor FPS del mando derecho."],
  joystickRgb: ["Joystick RGB", "RGB des joysticks", "Stick-Beleuchtung", "RGB de los joysticks"],
  fan: ["Fan", "Ventilateur", "Lüfter", "Ventilador"],
  fanControl: ["Fan control", "Contrôle du ventilateur", "Lüftersteuerung", "Control del ventilador"],
  fanSettings: ["Fan settings", "Réglages", "Lüftereinstellungen", "Ajustes del ventilador"],
  fanUnavailable: ["Fan control is unavailable.", "Le contrôle du ventilateur est indisponible.", "Die Lüftersteuerung ist nicht verfügbar.", "El control del ventilador no está disponible."],
  fanFault: ["Fan control is temporarily managed by the firmware.", "Le micrologiciel gère temporairement le ventilateur.", "Die Firmware steuert den Lüfter vorübergehend.", "El firmware controla temporalmente el ventilador."],
  fanConflict: ["Another fan override is active.", "Une autre commande de ventilation est active.", "Eine andere Lüftersteuerung ist aktiv.", "Hay otro control de ventilación activo."],
  fanReleaseFailed: ["Could not confirm firmware fan control.", "Impossible de confirmer la reprise par le micrologiciel.", "Die Lüftersteuerung durch die Firmware konnte nicht bestätigt werden.", "No se pudo confirmar el control del ventilador por el firmware."],
  fanHandoffPending: ["Waiting for the firmware to take over the fan.", "En attente de la reprise du ventilateur par le micrologiciel.", "Warten auf die Übernahme der Lüftersteuerung durch die Firmware.", "Esperando a que el firmware recupere el control del ventilador."],
  fanMode: ["Mode", "Mode", "Modus", "Modo"],
  fanCurve: ["Fan curve", "Courbe de ventilation", "Lüfterkurve", "Curva de ventilación"],
  fanFixed: ["Fixed speed", "Vitesse fixe", "Feste Drehzahl", "Velocidad fija"],
  fanLink: ["Link curves to power modes", "Lier les courbes aux modes de puissance", "Kurven mit Leistungsprofilen verknüpfen", "Vincular curvas a los modos de potencia"],
  fanProfile: ["Curve to edit", "Courbe à modifier", "Kurve zum Bearbeiten", "Curva que editar"],
  fanShared: ["Shared", "Commun", "Gemeinsam", "Compartido"],
  fanQuiet: ["Quiet", "Silencieux", "Leise", "Silencioso"],
  fanBalanced: ["Balanced", "Équilibré", "Ausgeglichen", "Equilibrado"],
  fanPerformance: ["Performance", "Performances", "Leistung", "Rendimiento"],
  fanCustom: ["Custom", "Personnalisé", "Benutzerdefiniert", "Personalizado"],
  fanPoint: ["Curve point", "Point de la courbe", "Kurvenpunkt", "Punto de la curva"],
  fanTemperature: ["Temperature", "Température", "Temperatur", "Temperatura"],
  fanSpeed: ["Fan speed", "Vitesse du ventilateur", "Lüfterdrehzahl", "Velocidad del ventilador"],
  fanRpm: ["RPM", "tr/min", "U/min", "RPM"],
  fanTarget: ["Target", "Cible", "Sollwert", "Objetivo"],
  fanStepped: ["Stepped curve", "Courbe par paliers", "Stufenkurve", "Curva escalonada"],
  fanSmoothing: ["Fan smoothing", "Lissage de la ventilation", "Drehzahlglättung", "Suavizado de la ventilación"],
  fanApply: ["Apply", "Appliquer", "Anwenden", "Aplicar"],
  fanReset: ["Restore defaults", "Rétablir les réglages par défaut", "Standardeinstellungen wiederherstellen", "Restaurar valores predeterminados"],
  fanResetConfirm: ["Restore all fan curves and settings to their defaults?", "Rétablir les réglages et toutes les courbes de ventilation par défaut ?", "Alle Lüfterkurven und Einstellungen auf die Standardwerte zurücksetzen?", "¿Restaurar todas las curvas y los ajustes de ventilación a sus valores predeterminados?"],
  rgbLighting: ["Joystick lights", "Éclairage des joysticks", "Stick-Lichter", "Luces de los joysticks"],
  rgbEffect: ["Effect", "Effet", "Effekt", "Efecto"],
  rgbStatic: ["Solid", "Statique", "Statisch", "Estático"],
  rgbBreathing: ["Breathing", "Pulsation", "Pulsieren", "Pulsación"],
  rgbChroma: ["Chroma", "Chromatique", "Chromatisch", "Cromático"],
  rgbRainbow: ["Rainbow", "Arc-en-ciel", "Regenbogen", "Arcoíris"],
  rgbColor: ["Color", "Couleur", "Farbe", "Color"],
  rgbBrightness: ["Brightness", "Luminosité", "Helligkeit", "Brillo"],
  rgbSpeed: ["Speed", "Vitesse", "Geschwindigkeit", "Velocidad"],
  rgbUnavailable: ["Joystick lighting is unavailable.", "L’éclairage des joysticks est indisponible.", "Die Stick-Beleuchtung ist nicht verfügbar.", "La iluminación de los joysticks no está disponible."],
  recalibrate: ["Recalibrate", "Recalibrer", "Neu kalibrieren", "Volver a calibrar"],
  gyroTest: ["Test gyroscopes", "Tester les gyroscopes", "Gyroskope testen", "Probar giroscopios"],
  gyroTestButton: ["Gyroscope test", "Test gyroscope", "Gyroskop testen", "Probar giroscopio"],
  gyroTestRecenter: ["Recenter preview", "Recentrer l’aperçu", "Vorschau zentrieren", "Centrar la vista previa"],
  gyroTestPhysical: ["Physical sensors", "Capteurs physiques", "Physische Sensoren", "Sensores físicos"],
  gyroTestOutput: ["Sent to the virtual controller", "Envoyé à la manette virtuelle", "An den virtuellen Controller gesendet", "Enviado al mando virtual"],
  gyroTestHint: [
    "Move the controllers to see their relative rotation.",
    "Bouge les manettes pour voir leur rotation relative.",
    "Bewege die Controller, um ihre relative Drehung zu sehen.",
    "Mueve los mandos para ver su rotación relativa.",
  ],
  gyroTestWaiting: ["Waiting for gyro data…", "En attente des données gyro…", "Warte auf Gyrodaten …", "Esperando datos del giroscopio…"],
  gyroTestNoOutput: [
    "No gyro data from the plugin relay.",
    "Aucune donnée gyro du relais du plugin.",
    "Keine Gyrodaten vom Plugin-Relay.",
    "El relé del complemento no envía datos del giroscopio.",
  ],
  gyroPitch: ["Pitch (X)", "Tangage (X)", "Nicken (X)", "Cabeceo (X)"],
  gyroYaw: ["Yaw (Y)", "Lacet (Y)", "Gieren (Y)", "Guiñada (Y)"],
  gyroRoll: ["Roll (Z)", "Roulis (Z)", "Rollen (Z)", "Alabeo (Z)"],
  calibrationHelp: [
    "Set the controllers down. Wait 5 seconds, then keep them still for 3 seconds.",
    "Pose les manettes. Attends 5 secondes, puis garde-les immobiles pendant 3 secondes.",
    "Lege die Controller ab. Warte 5 Sekunden und halte sie dann 3 Sekunden lang still.",
    "Apoya los mandos. Espera 5 segundos y, a continuación, mantenlos inmóviles durante 3 segundos.",
  ],
  applyingGyro: ["Changing gyro source…", "Application de la source…", "Gyro-Quelle wird gewechselt …", "Cambiando la fuente del giroscopio…"],
  xboxUnavailable: [
    "Xbox One Elite has no gyro. Your gyro selection is saved.",
    "La manette Xbox One Elite n’a pas de gyro. Ton choix de source est conservé.",
    "Xbox One Elite hat kein Gyroskop. Deine Auswahl der Gyro-Quelle bleibt gespeichert.",
    "El mando Xbox One Elite no tiene giroscopio. Se conserva la fuente seleccionada.",
  ],
  inputConnecting: ["Connecting to InputPlumber…", "Connexion à InputPlumber…", "Verbindung zu InputPlumber …", "Conectando con InputPlumber…"],
  requestFailed: [
    "Decky could not complete the request.",
    "Decky n’a pas pu terminer l’action.",
    "Decky konnte die Aktion nicht abschließen.",
    "Decky no pudo completar la acción.",
  ],
  nativeActive: ["Default gyro is active.", "Le gyro par défaut est actif.", "Der Standard-Gyro ist aktiv.", "El giroscopio predeterminado está activo."],
  nativeRestored: ["Default gyro restored.", "Gyro par défaut rétabli.", "Standard-Gyro wiederhergestellt.", "Se ha restaurado el giroscopio predeterminado."],
  rootRequired: [
    "Decky needs root access for this plugin. Reinstall the plugin and restart Decky.",
    "Decky a besoin des droits root pour ce plugin. Réinstalle le plugin puis redémarre Decky.",
    "Decky benötigt für dieses Plugin Root-Rechte. Installiere das Plugin neu und starte Decky neu.",
    "Decky necesita permisos de root para este complemento. Reinstala el complemento y reinicia Decky.",
  ],
  gyroPreparing: [
    "Starting the gyro relay. Set the controllers down.",
    "Préparation du relais. Pose les manettes.",
    "Gyro-Weiterleitung wird gestartet. Lege die Controller ab.",
    "Iniciando el relé del giroscopio. Apoya los mandos.",
  ],
  rightActive: ["Right gyro is active.", "Le gyro droit est actif.", "Rechter Gyro aktiv.", "El giroscopio derecho está activo."],
  leftActive: ["Left gyro is active.", "Le gyro gauche est actif.", "Linker Gyro aktiv.", "El giroscopio izquierdo está activo."],
  calibrationWait: [
    "Set the controllers down. Calibration starts in 5 seconds.",
    "Pose les manettes. La calibration démarre dans 5 secondes.",
    "Lege die Controller ab. Die Kalibrierung beginnt in 5 Sekunden.",
    "Apoya los mandos. La calibración empezará en 5 segundos.",
  ],
  calibrationHold: [
    "Keep the controllers still for 3 seconds.",
    "Garde les manettes immobiles pendant 3 secondes.",
    "Halte die Controller 3 Sekunden lang still.",
    "Mantén los mandos inmóviles durante 3 segundos.",
  ],
  calibrationNeeded: [
    "Calibrate the gyros before starting the relay.",
    "Calibre les gyros avant de lancer le relais.",
    "Kalibriere die Gyros, bevor du die Weiterleitung startest.",
    "Calibra los giroscopios antes de iniciar el relé.",
  ],
  calibrationFailed: [
    "Calibration failed. Set the controllers down and try again.",
    "La calibration a échoué. Pose les manettes et réessaie.",
    "Kalibrierung fehlgeschlagen. Lege die Controller ab und versuche es erneut.",
    "La calibración ha fallado. Apoya los mandos y vuelve a intentarlo.",
  ],
  gyroReconnect: [
    "Gyro disconnected. Waiting for the controller…",
    "Source gyro interrompue. En attente de la manette…",
    "Gyro getrennt. Warten auf den Controller …",
    "Giroscopio desconectado. Esperando al mando…",
  ],
  relayRetry: [
    "Gyro relay interrupted. Retrying in a few seconds…",
    "Relais gyro interrompu. Nouvelle tentative dans quelques secondes…",
    "Gyro-Weiterleitung unterbrochen. Neuer Versuch in wenigen Sekunden …",
    "Relé del giroscopio interrumpido. Se volverá a intentar en unos segundos…",
  ],
  filterFailed: [
    "Could not set the Legion Go 2 motion sensors. See the Decky log for details.",
    "Impossible de régler les capteurs de mouvement de la Legion Go 2. Consulte le journal Decky pour les détails.",
    "Die Bewegungssensoren des Legion Go 2 konnten nicht eingestellt werden. Details stehen im Decky-Protokoll.",
    "No se pudieron configurar los sensores de movimiento de la Legion Go 2. Consulta el registro de Decky.",
  ],
  gyroInitializing: [
    "Waiting for the driver to confirm gyro settings…",
    "En attente de la confirmation des réglages gyro par le pilote…",
    "Warte auf die Bestätigung der Gyro-Einstellungen durch den Treiber …",
    "Esperando a que el controlador confirme los ajustes del giroscopio…",
  ],
  waitingForGyroControllers: [
    "Waiting for the controllers to reconnect…",
    "En attente de la reconnexion des manettes…",
    "Warte, bis die Controller wieder verbunden sind …",
    "Esperando a que se vuelvan a conectar los mandos…",
  ],
  restoreFailed: [
    "Could not restore the default input profile. See the Decky log for details.",
    "Impossible de rétablir le profil d’entrée par défaut. Consulte le journal Decky pour les détails.",
    "Das Standard-Eingabeprofil konnte nicht wiederhergestellt werden. Details stehen im Decky-Protokoll.",
    "No se pudo restaurar el perfil de entrada predeterminado. Consulta el registro de Decky.",
  ],
  relayFailed: [
    "Gyro relay error. See the Decky log for details.",
    "Erreur du relais gyro. Consulte le journal Decky pour les détails.",
    "Fehler bei der Gyro-Weiterleitung. Details stehen im Decky-Protokoll.",
    "Error del relé del giroscopio. Consulta el registro de Decky.",
  ],
  buttonsFailed: [
    "Could not apply button mappings. See the Decky log for details.",
    "Impossible d’appliquer les affectations. Consulte le journal Decky pour les détails.",
    "Die Tastenbelegung konnte nicht angewendet werden. Details stehen im Decky-Protokoll.",
    "No se pudieron aplicar las asignaciones. Consulta el registro de Decky.",
  ],
  installFailed: [
    "Could not install the OGUI extension.",
    "Impossible d’installer l’extension OGUI.",
    "Die OGUI-Erweiterung konnte nicht installiert werden.",
    "No se pudo instalar la extensión de OGUI.",
  ],
  restartRequested: ["Steam restart requested…", "Relance de Steam demandée…", "Steam-Neustart angefordert …", "Se ha solicitado reiniciar Steam…"],
  restartFailed: ["Could not restart Steam.", "Impossible de relancer Steam.", "Steam konnte nicht neu gestartet werden.", "No se pudo reiniciar Steam."],
  controllerSavedUnverified: [
    "Selection saved in OGUI. Check the active controller.",
    "Choix enregistré dans OGUI. Vérifie la manette active.",
    "Auswahl in OGUI gespeichert. Prüfe den aktiven Controller.",
    "Selección guardada en OGUI. Comprueba el mando activo.",
  ],
  controllerDeviceMissing: [
    "Selection saved in OGUI. Legion Go 2 was not detected.",
    "Choix enregistré dans OGUI. Legion Go 2 introuvable.",
    "Auswahl in OGUI gespeichert. Legion Go 2 wurde nicht erkannt.",
    "Selección guardada en OGUI. No se detecta la Legion Go 2.",
  ],
  controllerGameOverride: [
    "Default saved. This game uses its own controller profile.",
    "Choix par défaut enregistré. Ce jeu utilise son propre profil de manette.",
    "Standard gespeichert. Dieses Spiel verwendet ein eigenes Controller-Profil.",
    "Valor predeterminado guardado. Este juego usa su propio perfil de mando.",
  ],
  controllerSaveFailed: [
    "OGUI could not save the controller selection.",
    "OGUI n’a pas pu enregistrer le choix de manette.",
    "OGUI konnte die Controller-Auswahl nicht speichern.",
    "OGUI no pudo guardar la selección de mando.",
  ],
  controllerUnconfirmed: [
    "OGUI did not confirm the controller change.",
    "OGUI n’a pas confirmé le changement de manette.",
    "OGUI hat den Controller-Wechsel nicht bestätigt.",
    "OGUI no confirmó el cambio de mando.",
  ],
} satisfies Record<string, Translations>;

export type MessageKey = keyof typeof catalog;

export function detectLocale(value: unknown): Locale {
  const language = typeof value === "string" ? value.trim().toLowerCase().split(/[-_]/, 1)[0] : "";
  switch (language) {
    case "french": case "fr": return "fr";
    case "german": case "de": return "de";
    case "spanish": case "latam": case "es": return "es";
    default: return "en";
  }
}

let lastLocale: Locale = "en";

export function useTranslation() {
  const [locale, setLocale] = useState(lastLocale);
  useEffect(() => {
    const settings = typeof SteamClient === "undefined" ? undefined : SteamClient.Settings;
    let alive = true;
    let request = 0;
    const refresh = async () => {
      const current = ++request;
      const detected = await Promise.resolve()
        .then(() => settings?.GetCurrentLanguage?.())
        .then(detectLocale, () => "en" as const);
      if (alive && current === request) {
        lastLocale = detected;
        setLocale(detected);
      }
    };
    void refresh();
    let subscription: ReturnType<NonNullable<typeof settings>["RegisterForSettingsChanges"]> | undefined;
    try {
      subscription = settings?.RegisterForSettingsChanges?.(() => void refresh());
    } catch (error) {
      console.warn("Legion Go 2 Controller:", error);
    }
    return () => {
      alive = false;
      subscription?.unregister();
    };
  }, []);

  const t = (key: MessageKey) => catalog[key][index[locale]];
  const statusText = (key?: string) => {
    if (!key) return "";
    return t(Object.prototype.hasOwnProperty.call(catalog, key) ? key as MessageKey : "requestFailed");
  };
  return { t, statusText, locale };
}
