# Audit des événements et de la restitution au firmware

## Bêta 20 — extraction du déchargement et de la supervision

`main.py` conserve les points d’entrée de Decky. `plugin_unload.py` coordonne l’arrêt des tâches et les restitutions en parallèle. `event_supervisor.py` regroupe les observateurs, les notifications, les délais de reprise et la boucle de supervision. Les méthodes partagent les mêmes verrous et instances de modules que le plugin.

Le 28 décembre 2026, hors jeu, le rechargement de la bêta 20 par Decky a produit une trace complète de déchargement en 124 ms. Le journal confirme le retour du ventilateur au firmware et la restauration du profil OGUI. Sur Steam Deck, le plugin a signalé les modes gauche puis droit actifs. Après le passage de DualSense Edge à Xbox One Elite puis le retour à DualSense Edge, le mode droit est redevenu actif. Le relais a signalé les boutons actifs à chaque changement de cible.

### Testeur de gyroscope de la bêta 20 `bus4` le 28 décembre 2026

Avec `bus3`, les appels Decky `get_gyro_test` et `get_controller_batteries` échouaient avec `No module named 'targets'`. Le relais autonome voyait le répertoire du plugin, contrairement au module chargé par Decky. Les contrôles HID et InputPlumber seuls ne détectaient donc pas la panne du testeur.

Seul `relay.py` change dans le ZIP `bus4`. Le chargement par fichier résout désormais `targets.py` à côté du relais. Sur la Legion en mode Steam Deck natif, 100 appels consécutifs du testeur via Decky ont renvoyé 100 trames d’horodatage croissant avec les deux capteurs. La lecture des batteries renvoie un dictionnaire vide avec les deux manettes attachées, comme prévu. Les quatre empreintes des réglages sont inchangées.

Le mainteneur a confirmé que la représentation 3D suit les mouvements et que le message d’attente disparaît. Il a également vérifié l’affichage avec les manettes détachées, après leur remise sous tension au retour de veille et après un redémarrage.

### Nouvelle vérification de la bêta 20 `bus3` le 28 décembre 2026

Les fichiers installés correspondent à l’archive `bus3`. Deux veilles s2idle hors jeu avec réveil automatique ont conservé le même processus de relais. Les délais de confirmation sont mesurés depuis la sortie de veille du noyau.

| Cible et mode | Durée du cycle | Anneaux à 100 | Confirmation HID |
|---|---:|---:|---:|
| Steam Deck, natif | 39,57 s | 5,28 s | 6,31 s |
| DualSense Edge, droit | 39,24 s | 5,34 s | 6,38 s |

Après chaque reprise, les capteurs actifs et les affectations InputPlumber correspondent au réglage attendu. Le redémarrage complet a conservé la DualSense Edge et le gyro droit après un passage transitoire par Xbox One Elite. Le plugin a terminé son déchargement en 129 ms, Decky a mesuré 0,2 s. Les arrêts forcés à cinq secondes concernaient CSS Loader, Hyrule Tracker et DeckyHub.

Les appuis et relâchements physiques de Desktop puis Page ont produit F1 puis Insert après la première reprise et après le redémarrage. Après retour à Steam Deck en mode natif, les quatre fichiers de réglages ont retrouvé leurs empreintes SHA-256 initiales.

### Reprise après veille le 28 décembre 2026

Deux cycles s2idle hors jeu. La durée va de l’entrée en veille à la sortie consignées par le noyau. Les délais suivants partent de `PM: suspend exit` et indiquent les confirmations dans le journal du plugin. Ils ne mesurent pas la latence des entrées dans Steam.

| Cible et mode | Durée du cycle | Relais actif | Luminosité rétablie à 100 | Réglage gyro confirmé |
|---|---:|---:|---:|---:|
| Steam Deck, natif, réveil manuel | 28,50 s | +3,32 s | +5,07 s | +6,11 s |
| DualSense Edge, droit, réveil RTC | 40,43 s | +3,36 s | +5,11 s | +6,16 s |

Après chaque reprise, lecture de la cible InputPlumber et du profil actif par D-Bus. Les règles Desktop → F1 et Page → Insert sont présentes une seule fois chacune. Le pilote confirme les deux capteurs en mode natif et le droit seul en mode droit. Au premier réveil, les attributs sont encore indéterminés lors de la première lecture, puis se stabilisent sans intervention. Les empreintes SHA-256 des quatre fichiers de réglages sont identiques avant et après chaque cycle.

En fin d’essai, Steam Deck est à nouveau la préférence OGUI et la cible active. Les deux capteurs sont activés, les quatre empreintes initiales sont retrouvées et aucune alarme RTC ne subsiste. Ces essais ne couvrent pas le détachement physique, le mode Bureau, le redémarrage ni une session de jeu.

Après retour sur Steam Deck en mode natif, deux appuis physiques isolés ont confirmé les affectations sur le clavier virtuel InputPlumber. Desktop a émis `KEY_F1` et Page a émis `KEY_INSERT`, chacun avec un appui et un relâchement, sans doublon.

### Détachement et rattachement le 28 décembre 2026

Essai hors jeu avec la cible Steam Deck et le gyro natif. Après chaque manipulation, le test gyro de Decky a identifié séparément la position des deux manettes et fourni des mesures pour les deux capteurs. Les niveaux de batterie ci-dessous proviennent de la lecture du plugin.

| Manette gauche | Manette droite | Batteries signalées |
|---|---|---|
| Détachée | Attachée | Gauche 100 % |
| Détachée | Détachée | Gauche 99 %, droite 100 % |
| Attachée | Détachée | Droite 99 % |
| Attachée | Attachée | Aucune |

Après chacune des quatre transitions, InputPlumber confirme la cible Steam Deck et les deux règles de boutons. Les deux attributs `imu_enabled` sont actifs et le pilote confirme le retour de la luminosité à 100. Le processus du relais est resté le même. Avec les deux manettes détachées, puis avec les deux rattachées, les appuis sur Desktop et Page ont produit respectivement F1 et Insert sur le clavier virtuel, avec un appui et un relâchement chacun. Les empreintes des quatre fichiers de réglages sont identiques au départ, en mode détaché et après rattachement.

### Passage au Bureau, retour en mode Jeu et redémarrage le 28 décembre 2026

Hors jeu, la session active est passée de gamescope à KDE Plasma puis à gamescope. Le même relais a traversé ces deux transitions. Dans les deux sessions, InputPlumber a conservé la cible Steam Deck et les règles Desktop → F1 et Page → Insert. Les deux capteurs sont restés actifs.

Le changement d’identifiant de démarrage du noyau confirme le redémarrage complet. À la relance, le journal indique Xbox One Elite à 09:02:56 puis Steam Deck à 09:02:58. En mode Jeu, Decky confirme la bêta 20, la préférence OGUI Steam Deck, le mode natif et les deux capteurs en fonctionnement. La luminosité du pilote, relevée à 21 à 09:03:04, est revenue à 100 sans intervention. Les deux boutons physiques ont produit F1 puis Insert, chacun avec un appui et un relâchement. Les empreintes SHA-256 des quatre fichiers de réglages correspondent à celles du départ au Bureau, au retour en mode Jeu et après redémarrage.

**Réserve sur le déchargement à l’arrêt du système.** À 09:02:16, Decky signale un envoi de SIGKILL après cinq secondes pour la bêta 20 et cinq autres plugins. Le journal du plugin ne confirme pas la fin du déchargement ni la restitution au firmware lors de cet arrêt. Le rechargement isolé en 124 ms ne couvre donc pas ce cas. Les journaux des démarrages antérieurs ne sont pas disponibles pour déterminer si le problème existait déjà.

### Diagnostic et correctif de fermeture du 28 décembre 2026

Avec Decky 4.0.0, une relance de `plugin_loader` reproduit le blocage de la bêta 20 initiale avant la première trace de déchargement. La mémoire résidente du processus du plugin passe de 54 768 à 765 496 Kio avant SIGKILL. Le chargeur envoie SIGTERM puis ferme la connexion. Si le lecteur traite la fin du flux avant le rappel du signal, il crée des tâches pour des messages vides sans rendre la main à asyncio. L’annulation dans `_unload` arrive alors trop tard.

Essai isolé avec le lecteur de Decky et un flux contenant une requête suivie d’une fermeture. Sans protection, l’essai a été interrompu après 100 messages vides. Avec la protection, la requête est conservée et aucun message vide n’est émis. Le correctif dans `plugin_unload.py` est limité au processus du plugin, à la version v4.0.0 et à la tâche serveur identifiée. Aucun fichier de Decky n’a été modifié.

| Essai corrigé hors jeu | Premier événement traité | Durée interne du déchargement | Arrêt mesuré par Decky |
|---|---|---:|---:|
| Relance du service à 09:08:31 | Rappel du signal, un lecteur annulé | 109 ms | 0,2 s |
| Redémarrage système à 09:08:55 | Fin de flux signalée à 09:08:55,486 | 1 335 ms | 1,4 s |

Dans les deux cas, le journal confirme la restitution du ventilateur au firmware et la fin du déchargement. Au redémarrage, systemd refuse de lancer les trois contrôles différés de désinstallation (OGUI, DSU et filtre Steam). InputPlumber a déjà quitté le bus lors de la restauration du relais à +1 332 ms. Cette restitution précise reste donc non confirmée. Au démarrage suivant, la préférence OGUI et la cible active sont Steam Deck, les deux capteurs sont actifs, la luminosité vaut 100 et les quatre empreintes initiales sont identiques. Un seul relais est présent.

Après redémarrage, les appuis physiques sur Desktop puis Page ont produit F1 puis Insert sur le clavier InputPlumber, avec un appui et un relâchement chacun.

Archive testée `LegionGo2Controller-v1.3.2-beta.20-eof.zip`, SHA-256 `abcfdbe87689e557144cef1b2eeb0c6d79b291cfa42f860382cfe01ecc9649a9`. Seuls `main.py` et `plugin_unload.py` diffèrent de l’archive initiale. Vérification du contenu installé après redémarrage.

### Arrêt de la machine et relance de Decky le 28 décembre 2026

Quand PID 1 indique `stopping`, les trois contrôles différés de désinstallation sont inutiles et systemd refuse de démarrer leurs unités. Le relais laisse disparaître le profil temporaire avec InputPlumber et son journal avec `/run`. Le plugin ne lance pas un second relais de récupération. Les capteurs et les éventuelles vibrations de profil sont restitués directement. Si l’état de systemd est inconnu, la restauration habituelle reste active.

| Essai hors jeu | Durée interne | Résultat |
|---|---:|---|
| Relance de Decky à 09:15:11 | 136 ms | Profil OGUI restauré, trois contrôles différés lancés |
| Redémarrage à 09:15:56 | 113 ms | Ventilateur rendu au firmware, restitution des capteurs terminée à +108 ms, aucun avertissement du plugin |

Decky mesure 0,2 s pour l’arrêt du plugin au redémarrage. InputPlumber termine à 09:15:57. Quatre autres plugins reçoivent SIGKILL à 09:16:01. Le temps de déchargement du plugin ne représente donc pas celui du service complet.

La cible Steam Deck, le mode droit et les cinq empreintes SHA-256, référence des capteurs comprise, sont identiques avant et après redémarrage. Le pilote confirme le capteur droit seul. Après retour au mode natif, les deux capteurs sont actifs, les quatre fichiers initiaux retrouvent leurs empreintes, la luminosité vaut 100 et un seul relais applique Desktop → F1 et Page → Insert.

Le clavier virtuel InputPlumber a émis F1 puis Insert, avec un appui et un relâchement pour chaque bouton physique.

Archive vérifiée après installation et redémarrage `LegionGo2Controller-v1.3.2-beta.20-shutdown.zip`, SHA-256 `b01849985fba6d99d49be8bf2b73c3ca00c20df3f407930979e97485804b6de9`.

### Profils Steam et non-Steam du 28 décembre 2026

Essais sur la bêta 20 corrigée pour l’arrêt, panneau Decky fermé à la sortie des jeux. La préférence OGUI reste Steam Deck. Le testeur confirme les commandes dans les deux jeux.

**Roboquest (692890).** Profil existant actif au lancement. DualSense Edge confirmé par InputPlumber, gyro natif, vibrations faibles, pavé tactile vibrant et Boost désactivé. Les anciens champs SMT et nombre de cœurs restent sans effet comme prévu. Desktop et Page émettent F1 et Insert, avec appui et relâchement. Après le retrait Steam à 09:21:15,969, retour à Steam Deck à +722 ms et boutons actifs à +1 052 ms. Boost actif, vibrations fortes et quatre empreintes initiales retrouvées.

**Super Mario Sunshine (4032052191).** Premier lancement du raccourci sans profil, réglages globaux confirmés. Création temporaire d’un profil Steam Deck avec gyro droit et Desktop → Fin, Page → Insert. Lecture des capteurs et des règles InputPlumber, puis réception des deux appuis et relâchements. Au deuxième lancement, chargement automatique de ce profil et nouvelle confirmation du capteur droit seul et des deux règles.

**Conflit transitoire reproductible.** Le relais signale « Un autre profil gyro temporaire est déjà actif » aux deux fermetures et au deuxième lancement de Sunshine. À la seconde fermeture, Steam signale le retrait à 09:24:05,264. Les lectures successives du profil InputPlumber, espacées d’environ 110 ms, montrent F1 et Insert à 09:24:06,016, les commandes par défaut OGUI à 09:24:06,682 puis F1 et Insert à 09:24:09,000. La première confirmation des boutons ne suffit donc pas. Le retour stable intervient environ 3,7 s après le retrait. La durée observée concerne les règles chargées, sans mesure d’appui pendant cet intervalle.

Après chaque fermeture, le gyro natif et les affectations globales reviennent automatiquement. Après vérification, retrait du seul profil de test et rechargement du plugin. Les quatre fichiers de réglages retrouvent leurs empreintes SHA-256 initiales. À l’accueil Steam, les boutons physiques produisent à nouveau F1 puis Insert avec un appui et un relâchement chacun.

### Capture D-Bus et correction du 28 décembre 2026

La capture des appels `LoadProfilePath`, `LoadProfileFromYaml` et du signal `PropertiesChanged` sur le composite a permis d’identifier la copie par son nom. Après la fermeture de Sunshine, OGUI recharge la copie du relais précédent alors que le nouveau relais a déjà appliqué F1. Environ 14 ms plus tard, OGUI charge son profil par défaut. Le relais a déjà détecté un autre identifiant et quitte. Le délai de relance explique les 2,23 s entre ce chargement par défaut et la nouvelle demande de profil global.

Le même défaut apparaît avec les modules Python de la bêta 19 sur la même installation, interface de la bêta 20 conservée. À 09 h 39 min 54 s, la copie OGUI du jeu réapparaît après le nouveau profil global. La réapplication suivante arrive 2,23 s après le profil par défaut. Le contenu de l’extension OGUI est identique dans les deux archives.

Le relais des boutons relit le nom pendant au plus 775 ms d’attente cumulée en présence d’une autre copie OGUI. Il vérifie le propriétaire à chaque lecture et refuse toujours une copie persistante. Après retour à une base vérifiée, il publie un nouvel identifiant car OGUI mémorise les demandes refusées.

Avec `LegionGo2Controller-v1.3.2-beta.20-ogui2.zip`, deux cycles consécutifs de Sunshine confirment le gyro droit et Fin/Insert en jeu puis les deux capteurs et F1/Insert à l’accueil. Les appels de réapplication suivent le dernier chargement par défaut de 35 puis 38 ms. Les confirmations stables arrivent 1,676 et 2,100 s après le retrait Steam. Ces temps mesurent les transitions logicielles. Les appuis et relâchements physiques ont été vérifiés séparément en jeu et à l’accueil. La nouvelle copie OGUI est présente après chaque fermeture.

Après retrait du profil temporaire, nouvel essai de Roboquest sur la même construction. DualSense Edge, gyro natif, vibrations faibles et Boost désactivé en jeu. Après retrait Steam, la cible Steam Deck revient en 1,443 s et le relais confirme les boutons en 1,752 s. Lecture de F1/Insert, des deux capteurs actifs, des vibrations fortes et du Boost actif. Les quatre empreintes des réglages sont inchangées.

### Enchaînement rapide des jeux le 28 décembre 2026

Sur la bêta 20 `ogui2`, lancement automatique du jeu suivant dès le retrait du précédent dans le journal Steam, Decky fermé. Le plugin détecte Sunshine sans profil après 1,618 s et Roboquest au retour après 2,929 s. Dans les deux sens, Steam signale un intervalle sans jeu.

Les deux sessions de Roboquest utilisent la DualSense Edge, les vibrations faibles et le Boost désactivé. Sunshine et l’accueil utilisent Steam Deck, les vibrations fortes et le Boost activé. Le gyro reste natif avec les deux capteurs actifs. Les trois sessions ont produit les appuis et relâchements de Desktop → F1 et Page → Insert. Les affectations sont identiques dans les deux configurations.

Échantillonnage du profil InputPlumber environ toutes les 110 ms. Entre la première lecture du profil par défaut OGUI sans F1/Insert et la première lecture des affectations restaurées, on observe 1,55 s vers Sunshine, 0,65 s vers Roboquest et 1,12 s vers l’accueil. Aucun appui physique testé pendant ces intervalles. Au premier passage, InputPlumber signale la disparition de `event16` et la commande `busctl tree` du relais échoue 33 ms plus tard. Le relais confirme les boutons 919 ms après cette erreur, sans intervention. Aucun conflit de profil temporaire.

À la dernière fermeture, la cible globale revient en 1,140 s et le relais confirme les boutons en 1,449 s après le retrait Steam. Les quatre empreintes SHA-256 initiales sont retrouvées et le fichier temporaire de vibration a disparu.

### Changements de cible et inventaire D-Bus du 28 décembre 2026

Pendant quatre changements de cible hors jeu, 6 des 304 appels de contrôle à `busctl tree` échouent. Dans les six cas, la lecture ciblée de la racine InputPlumber puis du nom du composite retrouve la Legion. Cela concorde avec la disparition de périphériques pendant le parcours récursif, sans identifier précisément l’objet fautif. Sur une version intermédiaire, la restauration à la sortie du relais utilise encore cet inventaire et masque l’erreur initiale lors de deux chargements OGUI espacés de quelques millisecondes.

La bêta 20 `bus3` limite la découverte et la récupération aux composites de la racine. Le relais reste actif si les affectations ne changent pas. Il renouvelle l’identifiant de la copie en changeant de fichier de base et relit une fois le profil si son chemin change en cours de préparation.

Mesure avant et après à partir des mêmes lignes `Successfully loaded device profile` du journal InputPlumber. Pour chaque changement de cible, durée entre le premier chargement par défaut et la première restauration des règles. Un seul aller-retour par version. Ces durées excluent la reconnaissance du jeu et la reconnexion de la manette par Steam.

| Transition | ogui2 | bus3 |
|---|---:|---:|
| Roboquest vers Sunshine sans profil | 1 565 ms | 77 ms |
| Sunshine vers Roboquest | 708 ms | 43 ms |
| Roboquest vers l’accueil | 1 196 ms | 68 ms |

Même relais pendant les trois sessions, aucune erreur de parcours D-Bus. Dans Sunshine, la copie OGUI est absente malgré la publication des règles. Des rechargements supplémentaires du profil par défaut autour des changements de focus nécessitent chacun 26 à 40 ms de réapplication. La copie est de nouveau présente dans Roboquest et à l’accueil. Les trois tests physiques en jeu confirment les appuis et relâchements F1/Insert, hors fenêtres de transition. Les cibles, vibrations et états du Boost sont conformes. Les deux capteurs sont actifs en mode natif et les quatre empreintes initiales sont retrouvées à l’accueil.

## Bêta 19 — diagnostic des transitions

Le rapport à la demande contient les 80 dernières transitions et des compteurs cumulés depuis le chargement. Les temps monotones excluent la durée de veille. Les événements Steam indiquent l’AppID et la source, sans reprendre le titre du jeu. Les lignes `profile` décrivent la demande. Les événements `target.confirmed`, `target.unconfirmed` et `target.confirmed_late` distinguent les résultats de la vérification de la cible temporaire ou de la restitution globale. Le résultat du filtre gyro figure dans `gyro.result`. Une nouvelle tentative sur les capteurs incrémente `retry.gyroInitializing` sans répéter la ligne d’état.

Les compteurs `signal.*` mesurent les notifications reçues par le superviseur, y compris les déclenchements internes. Le bus peut déjà avoir regroupé plusieurs signaux. Le compteur `supervisor.wakes` indique combien de fois le superviseur a quitté son attente. Chaque `target.busctl_fallback.*` correspond à une lecture de cible basculée vers busctl après un échec d’ouverture de sd-bus, y compris lors de l’export. Une lecture peut lancer plusieurs commandes. Les compteurs absents valent zéro. Aucune nouvelle minuterie, lecture matérielle ou écriture périodique. Les traces de déchargement restent dans le journal Decky.

Sur la Legion, le 28 décembre 2026 à 08 h 36, le rapport exporté après un cycle Roboquest contient 19 événements ordonnés. Depuis la notification Steam de lancement, DualSense Edge est confirmée à +504 ms et les boutons à +772 ms. Depuis la notification de retrait, la demande globale commence à +25 ms, Steam Deck est confirmée à +843 ms et le relais signale les boutons actifs à +1 170 ms. Contrôle séparé après export — Steam Deck, F1 et Insert, deux capteurs actifs, vibration forte, Boost actif, quatre fichiers de réglages inchangés. Le rapport compte 74 notifications du bus système, 3 de Steam et une au démarrage pour 21 réveils du superviseur, sans repli de lecture de cible vers busctl. Ce cycle inclut des changements de manette et ne mesure pas le repos.

## Bêta 18 — état des gyroscopes à la reprise

Essais RTC à l’accueil Steam, manettes attachées, panneau fermé. Les temps partent de `PM: suspend exit`. Une sonde temporaire ouvre en lecture seule le périphérique HID Lenovo après sa réapparition. Elle repère la première trame 0x74 avec des données de mouvement non nulles par côté, selon les positions utilisées par le décodeur DSU. Elle relève aussi les deux attributs `imu_enabled` environ toutes les 160 ms. Ces mesures indiquent la première observation de chaque état et ne mesurent pas la latence de Steam Input.

| Version | Cible et sélection | Première trame conforme | Deux états lisibles | Confirmation du plugin |
|---|---|---:|---:|---:|
| 17 | Steam Deck, les deux | 2,44 s | 6,14 s | non instrumentée |
| 17 | DualSense Edge, gauche | 2,47 s | 6,14 s | non instrumentée |
| 18 | DualSense Edge, gauche | 2,47 s | 6,18 s | 6,38 s |
| 18 | DualSense Edge, droit, essai 1 | 0,65 s | sonde arrêtée à 3,81 s | 4,57 s |
| 18 | DualSense Edge, droit, essai 2 | 2,46 s | 6,16 s | 6,34 s |
| 18 | Steam Deck, les deux | 2,45 s | 6,13 s | 6,35 s |

Après les quatre reprises de la bêta 18, InputPlumber confirme la cible demandée et les touches F1 et Insert. À la fin des essais, les empreintes des quatre fichiers de réglages correspondent à l’état initial. Steam Deck est la cible globale et active, les deux capteurs sont activés et aucune alarme RTC ne subsiste.

Le pilote peut renvoyer `unknown` alors que les données du côté sélectionné sont déjà présentes. Aucune notification de disponibilité observée sur les nouveaux attributs. La bêta 18 distingue l’initialisation de la déconnexion. Elle attend une lecture valide des deux côtés avant de confirmer le réglage. En mode natif sans restauration en attente, elle laisse les valeurs du firmware intactes. En mode filtré elle ne modifie que les valeurs divergentes.

En cas d’état inconnu, une seule tâche effectue au maximum dix nouvelles tentatives ciblées, sans redétecter la manette virtuelle. Chaque tentative consulte le mode courant sous verrou. La séquence s’arrête à la confirmation, au déchargement ou à épuisement des tentatives. Un nouvel événement peut alors relancer la vérification. La sonde de mesure ne fait pas partie du plugin.

## Bêta 17 — sauvegarde des manettes dans l’overlay OGUI

Sur la bêta 16 avec Sunshine, OGUI 0.46.1 enregistre Xbox One Elite à 02 h 11 min 30 s puis Steam Deck à 02 h 12 min 08 s dans le profil global. Le chemin enregistré est correct, mais [GamepadSettings](https://github.com/ShadowBlip/OpenGamepadUI/blob/115e93994aa32c370d88dd39fec84d4c085062c2/core/ui/card_ui/gamepad/gamepad_settings.gd#L145-L205) sauvegarde aussi son objet de travail en quittant l’écran. Celui-ci contenait le nom de session, F1 et Insert. Aucun profil de jeu OGUI n’a été créé pendant ce test.

Après sauvegarde des trois fichiers touchés, restauration du profil global depuis la variante Hori intacte, identique au SHA-256 initial `c855e7f99986f3552b15611a675ab331956198fc47319c81902e28383ee0e597`. La variante Xbox utilise les mêmes données. Celle de Steam Deck conserve en plus sa règle de pavé tactile.

L’extension Legion Go 2 Controller conserve son identifiant `legion-gyro-ogui`. À l’entrée dans l’éditeur, après le chargement par OGUI, elle remplace uniquement l’objet portant le nom exact de la copie temporaire active par une lecture indépendante du profil permanent. Les modifications de l’utilisateur restent enregistrables. Si le gestionnaire attendu de l’éditeur manque, le relais classique reste responsable des boutons. Vérifier ce point lors des mises à jour d’OGUI.

Avec l’extension 0.1.17, deux sauvegardes Xbox One Elite dans Sunshine puis retour à Steam Deck. Commandes fonctionnelles, profil global intact, F1 et Insert présents dans InputPlumber. Au lancement de Steam, l’initialisation de l’extension peut précéder celle de l’éditeur. La version 0.1.18 attend le premier battement existant pour proposer la copie, sans ajouter de minuteur.

Avec le ZIP final et l’extension 0.1.18, relance de Steam seule, copie active dès la nouvelle session. À l’accueil, passage de Steam Deck à DualSense Edge puis retour sur Steam Deck dans OGUI. Cibles confirmées par InputPlumber, contrôles fonctionnels, profils permanents intacts. Les 61 fichiers installés correspondent au ZIP. Deux secondes après arrêt de Decky, OpenGamepadUI Default est actif avec ui_osk et QuickAccess2, sans F1 ni Insert. Aucun ancien relais, journal ou fichier de copie restant. Après redémarrage de Decky, retour de F1 et Insert dans la copie temporaire, Steam Deck actif, empreintes des réglages inchangées.

## Bêta 16 — boutons et changements de profil OGUI

Sur la Legion le 28 décembre 2026, le moniteur D-Bus de la bêta 15 identifie le même processus OGUI aux deux appels LoadProfilePath de la reprise de Roboquest. InputPlumber charge le profil standard à 01 h 48 min 42,374 s puis 43,565 s. Le relais réécrit le YAML 69 et 48 ms plus tard. Le journal OGUI attribue le second chargement à [LaunchManager](https://github.com/ShadowBlip/OpenGamepadUI/blob/115e93994aa32c370d88dd39fec84d4c085062c2/core/global/launch_manager.gd#L487-L540). Ignorer ce deuxième événement ferait perdre les boutons.

Après vérification du profil actif, le relais publie uniquement les règles de boutons, la cible, son PID et le nom de session dans /run/legion-go-2-buttons.json. Le journal de restauration reste privé. L’extension fournit à OGUI une copie temporaire du profil standard avec ces règles. OGUI conserve ses adaptations du pavé tactile et ses changements de cible. Le relais vérifie les affectations lors de la première apparition de la copie et intervient si elles manquent. Un vrai changement de profil peut toujours nécessiter une écriture.

Le mécanisme se limite au profil global standard reconnu par empreinte avec une seule manette composite Legion. Les chemins spécifiques aux jeux restent prioritaires. Le relais classique reste disponible pour les profils personnalisés. À chaque battement OGUI existant de 1 s, l’extension vérifie la présence de la demande et du processus. Ce contrôle reste périodique, sans minuteur supplémentaire. Les signaux de changement des réglages protègent le chemin sur disque quand OGUI sauvegarde toute sa configuration. Le retrait du relais et le démarrage de l’extension nettoient les copies.

### Mesures sur la Legion

La première construction avec l’extension 0.1.15 a supprimé les deux corrections à la reprise de Roboquest. Elle laissait deux fichiers dérivés après le déchargement et une sauvegarde OGUI a enregistré le chemin temporaire. La révision 0.1.16 reprend la convention de nommage de [la fonction OGUI](https://github.com/ShadowBlip/OpenGamepadUI/blob/115e93994aa32c370d88dd39fec84d4c085062c2/core/systems/input/input_plumber.gd#L51-L106) et rétablit le chemin sur disque après sauvegarde.

ZIP final, Roboquest, interface Decky fermée. L’unique application initiale du relais sur DualSense Edge a lieu à 01 h 56 min 56,101 s. Cinq chargements de la copie en jeu, dont quatre pendant les deux ouvertures et fermetures du menu Steam, puis deux à la reprise à +3,462 et +5,050 s depuis la sortie de veille du noyau. Aucun nouvel envoi YAML du relais sur les sept chargements. InputPlumber continue de vider puis charger ses règles à chaque demande OGUI. Après reprise, F1 et Insert sont présents, le relais conserve son PID, la vibration reste faible, le Boost reste coupé et les deux capteurs reviennent à true après une phase unknown.

À la fermeture de Roboquest, la cible Steam Deck revient en 1,071 s et le relais confirme les boutons à 01 h 59 min 10,700 s. Les douze chargements OGUI suivants, jusqu’à la fermeture de Sunshine et au retour à l’accueil, utilisent la copie sans réapplication du relais. Commandes fonctionnelles dans les deux jeux selon le testeur. Le profil de base conserve son empreinte et les préférences globales sont rétablies.

Déchargement final en 109 ms, restitution du ventilateur journalisée à +12 ms, fin du relais à +78 ms et arrêt Decky du plugin en 0,2 s. Après 2 s, profil OpenGamepadUI Default actif, aucun fichier de copie ni journal temporaire, ancien relais absent. Les deux vérifications différées de désinstallation se sont terminées. Après redémarrage, un relais, Steam Deck, F1 et Insert, Boost actif et vibration forte. Les 61 fichiers installés correspondent au ZIP final.

## Bêta 15 — restauration à la fermeture du jeu

Le délai de secours de la bêta 14 pouvait atteindre 4 à 6 s avant même le traitement du profil si Steam ne signalait pas la dernière instance. Les anciennes traces ne permettent pas de déterminer quelle notification manquait. La bêta 15 écoute par inotify les ajouts au journal gameprocess_log.txt pendant le jeu. Seule une nouvelle ligne complète de retrait de cet AppID compte, y compris pour un identifiant signé. L’interface vérifie le numéro de publication avant de retirer toutes les instances. Le changement de jeu et le déchargement arrêtent cette écoute. Les notifications Steam et le rapprochement avec RunningApps restent disponibles en secours, notamment si le journal est absent ou remplacé. Aucun nouveau contrôle périodique.

Deux passages rapides Roboquest → Sunshine, panneau fermé, sur la première construction de test. Temps en secondes depuis la ligne de retrait de Roboquest, mesurés sur la Legion par notification des écritures des journaux. Le premier signal de boutons actifs ne garantit pas que le profil restera chargé en permanence.

| Essai | Cible Steam Deck dans InputPlumber | Boutons actifs | Reconnexion Steam | Boost observé actif | Lancement Steam terminé |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,25 | 1,57 | 1,76 | 3,23 | 3,67 |
| 2 | 1,36 | 1,68 | 1,86 | 3,32 | 3,13 |

Les deux restaurations sont parties du retrait Steam. Les commandes ont fonctionné dans les deux cas. Au deuxième passage, PowerStation a réactivé le Boost 193 ms après la fin du lancement Steam. OGUI recevait toutes les dérogations CPU et pouvait continuer à appliquer celle du jeu précédent. Dans le ZIP final, Decky publie uniquement la dérogation du jeu actif et la retire à la sortie. OGUI doit également reconnaître ce jeu pour appliquer sa dérogation. Les préférences enregistrées restent indépendantes.

Deux passages avec la correction Boost sur l’archive finale. Les délais partent du même événement de retrait.

| Essai | Cible Steam Deck dans InputPlumber | Boutons actifs | Reconnexion Steam | Boost actif | Lancement Steam terminé |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3 | 0,95 | 1,27 | 1,46 | 1,91 | 2,72 |
| 4 | 0,81 | 1,13 | 1,31 | 1,75 | 3,14 |

PowerStation a confirmé les deux réactivations. Les deux commandes de changement de profil ont débuté dans les 7 ms suivant le retrait. Lors du dernier passage, Steam a commencé deux actions à +2,16 s et +3,03 s. La première trace s’arrête à ShowNoControllerConfig, la seconde aboutit. Aucun changement de cible entre ces actions. La présence de cette étape dans le journal ne suffit pas à prouver un blocage. Des messages BUTTONS ACTIVE répétés sont visibles également hors reprise de veille. Leur origine reste à examiner.

Les 61 fichiers installés correspondent à l’archive de SHA-256 `f1b4fddff2b269d450bf643d71e0d37574c5a586331f4fc14bb1e72e0579a4d0`. Tests locaux Python, 161 réussites et 3 tests spécifiques à Linux ignorés. Sur la Legion, 40 tests isolés et un test inotify sur journal temporaire réussis. TypeScript, Rollup, tests Node et git diff --check réussis.

Après la fermeture de Sunshine à 01 h 43 min 15 s, le processus a disparu. À l’accueil, préférence et cible Steam Deck, F1 et Insert, deux capteurs actifs, vibrations fortes, pavé tactile actif, Boost actif et aucune dérogation CPU ou manette. Les quatre empreintes des réglages sont inchangées. Un seul relais et port DSU libre.

Le testeur rapporte plusieurs pressions rapides sur A au dernier passage, compatibles avec la double demande. Les quatre passages ont abouti avec commandes fonctionnelles. Le blocage durable observé en bêta 14 n’a pas été reproduit. Son origine reste indéterminée.

## Bêta 14 — transitions de profils et arrêt inattendu

Référence sur la Legion, panneau fermé. La préférence OGUI et la cible InputPlumber sont Steam Deck, sans cible temporaire. Le profil chargé contient F1 et Insert. Les deux IMU sont actives, les vibrations fortes, la vibration du pavé tactile activée, la luminosité à 100, le Boost actif et le port UDP 26760 libre. Comparaison des empreintes des fichiers du sélecteur (profils inclus), du biais gyro, de la luminosité et de la ventilation.

1. **Roboquest arrêté au menu par SIGKILL.** Seul le processus de jeu identifié par son exécutable et son identifiant Steam a reçu le signal via pidfd. Steam le retire à 01:13:38. Le Boost est revenu au relevé à +3 s. À +8 s, la cible réelle est Steam Deck, la cible temporaire est vide et les vibrations sont fortes. Le profil OGUI est encore visible à cet instant. Le relais confirme les boutons à 01:13:46,432. À +15 s, toute la référence concorde, avec un seul relais, aucun processus Roboquest et aucun journal temporaire de vibration. Les temps des relevés bornent les délais, sans identifier le moment où Steam a notifié le plugin.
2. **Metroid Dread vers Roboquest.** Avant fermeture, le raccourci active Steam Deck, Échap et F24 en plus de F1 et Insert, et désactive le Boost. Steam le retire à 01:21:05. OGUI libère la cible temporaire à 01:21:06. InputPlumber charge F1 et Insert seuls à 01:21:07,151 et le Boost revient pendant cette même seconde. Steam lance Roboquest à 01:21:17. Edge est confirmé à 01:21:17,590. Au menu, vibrations faibles, Boost désactivé, F1 et Insert seuls, deux IMU actives et commandes fonctionnelles. Les quatre fichiers persistants sont inchangés. Les 12 s entre les deux événements Steam laissent le temps au premier profil de se retirer.

3. **Roboquest vers Super Mario Sunshine sans profil, premier essai.** Steam retire Roboquest à 01:23:05. Le Boost revient à 01:23:08. À 01:23:12, Steam lance le raccourci et le dernier état enregistré est `ShowNoControllerConfig`. Aucun processus Sunshine créé pour cette tentative. InputPlumber confirme Steam Deck à 01:23:13,584. Steam déconnecte la manette 0 à 01:23:13 et connecte la 15 à 01:23:14. Après annulation manuelle et relance à 01:23:47, la même étape est franchie, le jeu et les commandes fonctionnent. Référence globale confirmée pendant le jeu et à l’accueil.
4. **Même transition en trois secondes.** Steam retire Roboquest à 01:26:27 et termine le lancement de Sunshine à 01:26:30, avant le changement de cible. Le Boost est déjà revenu à 01:26:30. InputPlumber confirme Steam Deck à 01:26:31,606 et le relais confirme les boutons à 01:26:31,797. Steam reconnecte la manette à 01:26:32. Commandes fonctionnelles et référence globale confirmée à 01:26:57. Le changement de manette coïncide avec la première anomalie mais ne suffit pas à l’expliquer.

Après fermeture de Sunshine à 01:27:18, vérification à 01:27:36 à l’accueil. Toutes les valeurs de référence et les quatre empreintes concordent. Un seul relais, aucun processus Sunshine ni journal de récupération OGUI, aucune cible temporaire et port DSU libre. Aucune activation DSU pendant cette série.

Pour départager la notification Steam, la réconciliation de `RunningApps` et le traitement backend, horodater ces trois étapes avant de modifier les délais. Le retrait du processus dans le journal Steam ne date pas la notification reçue par Decky. La surveillance de l’essai par SSH était limitée dans le temps.

Les six tests Node de `tests/test_game_profile_events.cjs` passent, dont deux nouveaux cas simulés couvrant une fermeture pendant un appel en cours et une disparition silencieuse pendant un chevauchement. Les 48 tests Python de `test_game_profiles.py` passent également.

## Bêta 14 — reprises avec sélection de capteur et profils

Essais supplémentaires en mode jeu, avec réveil RTC. Chaque ligne correspond à un cycle. Le délai des capteurs est celui de la première lecture conforme observée après `PM: suspend exit`, avec des relevés espacés de deux secondes pendant la reprise. La température, le régime réel et la cible sont lus ensemble après reprise dans le panneau Ventilation. Le plugin lit le tachymètre avant d’appliquer la nouvelle cible. Un écart ponctuel est donc possible. Aucune seconde commande du ventilateur pendant les essais.

| Configuration | Boutons | RGB | Capteurs confirmés | °C | Réel (tr/min) | Cible (tr/min) |
|---|---:|---:|---|---:|---:|---:|
| DualSense Edge, gauche | +3,07 s | +5,35 s | gauche seul à +6,63 s | 45 | 1 777 | 1 776 |
| DualSense Edge, droit | +3,06 s | +5,32 s | droit seul à +7,96 s | 46 | 1 782 | 1 776 |
| Xbox One Elite | +3,31 s | +5,30 s | les deux à +6,63 s | 50 | 1 816 | 1 800 |
| Roboquest, menu principal, DualSense Edge temporaire | +4,00 puis +5,21 s | +5,30 s | les deux à +6,57 s | 51 | 1 824 | 1 813 |

Sur Xbox One Elite, le filtre du gyro est suspendu, les deux capteurs physiques reviennent en mode natif et la préférence « droit » reste enregistrée. Après retour sur DualSense Edge, le panneau et la lecture du pilote confirment la sélection automatique du capteur droit seul.

Les quatre relevés manuels après reprise donnent des écarts de +1, +6, +16 et +11 tr/min. Ils ne mesurent ni le régime à l’instant du réveil ni le comportement sous forte charge.

### Roboquest avec profil actif

La préférence globale OGUI reste Steam Deck. Le profil temporaire DualSense Edge, le gyro natif, les vibrations faibles et le boost désactivé sont confirmés avant et après veille, avec les mêmes processus de jeu. Les anciens champs de profil concernant les quatre cœurs et le SMT sont conservés sans être appliqués dans cette version. Les 16 processeurs logiques sont restés en ligne.

Sur les sept reprises, le noyau annonce le périphérique HID Lenovo (interface USB input2) entre +2,02 et +2,29 s. La présence du périphérique ne garantit pas une lecture valide de chaque IMU. En mode natif sans restauration en attente, `HandleGyro._apply` peut sortir sans lecture. Le statut natif seul ne confirme donc pas la disponibilité des capteurs. Pour isoler le délai du plugin lors d’une prochaine reprise filtrée, horodater les retours du pilote et les tentatives du superviseur sans ajouter de boucle permanente.

Sur les six reprises sans jeu, une seule paire de chargements OGUI puis plugin apparaît dans les 12 premières secondes. Avec Roboquest, InputPlumber charge deux fois le fichier OGUI `global_default_overlay_ds5-edge.json` à +3,945 s et +5,159 s. Il efface les anciennes affectations à chaque chargement. Les boutons reviennent à +3,990 s et +5,207 s, soit 45 et 48 ms plus tard. Un seul relais présent au contrôle. `ProfileRouting.ensure` ignore déjà une notification si son profil est actif. Conserver les deux corrections et identifier l’auteur des appels D-Bus en amont sur une prochaine reproduction. Un seul cycle en jeu ne permet pas de généraliser.

À la fermeture normale du jeu, le boost est déjà rétabli au premier relevé sans processus Roboquest. Quatre secondes plus tard, la cible réelle est Steam Deck, la cible temporaire est vide, seul le gyro droit est actif, les vibrations sont fortes et le journal temporaire des vibrations a disparu. L’empreinte des profils de jeu reste identique pendant les essais.

Le testeur confirme que le menu du jeu répondait à la manette après la reprise. Après retour manuel au mode natif, les quatre empreintes initiales concordent, les deux IMU sont actives et le profil chargé contient F1 et Insert. Une lecture indisponible de la vibration du pavé tactile est suivie de trois confirmations positives.

## Bêta 14 — trois reprises sur la Legion Go 2

Test en mode jeu, sans jeu lancé, sur secteur, avec veille système `s2idle` et réveil RTC. Les temps sont relatifs à la ligne noyau `PM: suspend exit`. La durée entre entrée et sortie inclut les transitions. La colonne HID indique le premier ajout terminé de `hidraw1` dans InputPlumber. Les deux colonnes suivantes proviennent du journal du plugin.

| Cycle | Entrée à sortie | HID | BUTTONS ACTIVE | RGB confirmé de 0 à 100 |
|---|---:|---:|---:|---:|
| 1 | 24,81 s | +2,46 s | +2,89 s | +5,09 s |
| 2 | 24,17 s | +2,65 s | +3,07 s | +5,31 s |
| 3 | 32,77 s | +2,48 s | +3,09 s | +5,13 s |

Sur les cycles 2 et 3, des relevés ponctuels montrent que le fichier de consigne du ventilateur est déjà actualisé à la sortie du noyau (1 740 tr/min), puis évolue avec la courbe personnalisée. La vitesse physique du ventilateur reste à mesurer. Le fichier d’état OGUI est actualisé à +0,02 s et +0,58 s. Ces horodatages indiquent une activité, sans établir de dépendance entre les composants.

InputPlumber signale des pertes de sources lors de leur retrait. Les interfaces HID changent à chaque cycle. Au troisième réveil, les deux IMU et la vibration du pavé tactile renvoient encore `unknown` à +5,41 s puis `true` à +6,41 s. Au deuxième, les trois valeurs sont positives à +8,60 s. Une lecture ultérieure de l’IMU droite échoue, puis trois lectures successives confirment les deux IMU. Le message `BUTTONS ACTIVE` confirme le profil du relais uniquement. Pour le diagnostic, distinguer la présence des interfaces de la disponibilité de leurs valeurs et conserver les préférences tant que la lecture reste indéterminée.

Les empreintes SHA-256 comparées sur 14 caractères des quatre fichiers JSON (sélection et profils, biais gyro, luminosité et ventilation) restent identiques après chaque cycle. Même profil InputPlumber, cible réelle et préférence OGUI `deck-uhid`, gyro natif, vibrations fortes, luminosité 100 %, mode d’alimentation personnalisé, 16 processeurs logiques en ligne, SMT et boost actifs. Les PID d’OGUI, du backend, du relais et du garde restent identiques. Au contrôle final, F1 et Insert figurent dans le profil chargé, le port UDP 26760 est libre (DSU désactivé) et aucune alarme RTC ne subsiste.

Ces trois premiers cycles portent uniquement sur le mode natif avec la cible Steam Deck. Les essais complémentaires figurent en tête du rapport. Aucun observateur permanent ajouté.

## Bêta 14 — déchargement sur la Legion Go 2

Avec Decky 4.0.0, la bêta 13 rendait la ventilation au firmware, puis Decky terminait le backend par SIGKILL au bout de cinq secondes. Le [lecteur de socket de Decky](https://github.com/SteamDeckHomebrew/decky-loader/blob/v4.0.0/backend/decky_loader/localplatform/localsocket.py#L79-L116) peut recevoir une ligne vide en fin de flux et relancer la lecture sans rendre la main à la boucle asyncio. Le [chargeur ferme la connexion pendant l’arrêt](https://github.com/SteamDeckHomebrew/decky-loader/blob/v4.0.0/backend/decky_loader/plugin/plugin.py#L130-L163).

La bêta 14 annule la tâche correspondant au code exact du lecteur dans le processus du plugin avant la première attente de `_unload()`. Les autres tâches gardent leurs propres chemins d’arrêt. Ce correctif dépend d’un détail interne de Decky. Lors d’une mise à jour du chargeur, vérifier le nombre de lecteurs reconnus et la présence de `Unload complete` puis de `Unloaded` dans les journaux.

Deux cycles d’arrêt et de démarrage de Decky avec courbe personnalisée active ont donné les résultats suivants. Les mesures du registre ont été faites pendant l’arrêt sous verrou exclusif, à une seconde d’intervalle.

| Cycle | Fin de la restitution du ventilateur | Fin de _unload() | Arrêt mesuré par Decky | Commande EC | Régime réel (tr/min) |
|---|---:|---:|---:|---|---|
| 1 | 13 ms | 126 ms | 0,2 s | 0 puis 0 | 2 171 puis 2 341 |
| 2 | 13 ms | 106 ms | 0,2 s | 0 puis 0 | 1 960 puis 2 039 |

Dans les deux cas, un lecteur a été annulé. Aucun SIGKILL du plugin, aucun ancien backend, relais ou garde encore présent après l’arrêt. Les tâches transitoires de vérification de désinstallation ont pris fin après leur délai de grâce. Au redémarrage, la courbe liée au mode d’alimentation et le profil des boutons ont repris.

## Suivi de la version 1.3.2-beta.13

Le reste du rapport décrit la beta.12 avant correction. Pour la beta.13, le test de reproduction de la section 1 doit désormais afficher `2500 False True None`. Le verrou est libre et le journal permet au garde de reprendre la restauration. Le lancement de la fermeture du ventilateur ne dépend plus de la fin des nettoyages OGUI. Le relais reçoit son signal dès le début du déchargement. Une restauration native supplémentaire reste possible en présence d’un journal.

| Composant | Comportement de la beta.13 |
|---|---|
| Relais natif | Attente bloquante des signaux D-Bus, du clavier et du signal d’arrêt. Reconnexion toutes les 2 s en cas d’échec de l’abonnement ou de clavier attendu mais absent. |
| Supervision et veille | Signaux InputPlumber, logind, événements HID, fin du relais et tube DSU. Quatre délais de récupération des entrées en cas d’échec. En cas d’indisponibilité du bus, nouvel abonnement et contrôle des horloges après 5 s. |
| Interface | Notifications Decky pour le panneau, le DPI et la ventilation. Relectures à l’ouverture, sur action, pendant une confirmation ou après certaines erreurs. |
| OGUI 0.1.14 | Le traitement des requêtes et de la politique CPU partage le signal de présence à 1 s. Une commande peut donc attendre près d’une seconde avant traitement. Le pont Python attend les réponses par inotify sous Linux. |
| Profils | Fin du minuteur après l’initialisation sans jeu si Steam fournit son abonnement. Vérification locale toutes les 2 s pendant un jeu ou sans abonnement. Un lancement perdu pendant le repos peut attendre le prochain changement de visibilité ou événement Steam. |
| Travailleurs différés | Attente du PID Steam et des changements de fichiers. Le gyro attend les événements HID et l’annulation du jeton si les manettes sont absentes. Une erreur de lecture peut encore entraîner des tentatives espacées. |

La ventilation garde son intervalle de 3 s et le test interactif du gyro conserve son échantillonnage. Les essais Linux ont utilisé des registres simulés, un vrai verrou de fichier temporaire, un profil factice et un signal d’arrêt envoyé au processus de test. Ils n’ont pas modifié le plugin installé. Les essais matériels de la section 4 restent à faire, notamment la réception effective des notifications lors d’un changement de profil InputPlumber.

## État initial avant correction

Version de travail 1.3.2-beta.12. Examen du code local, tests simulés et inspection SSH en lecture seule. Les empreintes de main.py, fan_control.py et dist/index.js installés correspondent aux fichiers locaux. Celle de relay.py correspond après normalisation des fins de ligne en LF. La version chargée en mémoire et l’extension OGUI active restent à confirmer.

## 1. Ventilation et arrêt

**Défaut reproduit sur registre simulé.** Dans [FanControl](../backend/fan_control.py), activer une consigne fixe de 2 500 tr/min, puis ignorer les écritures de remise à zéro durant `close()`. La première tentative et la seconde dans le traitement d’erreur échouent à la relecture. Le registre simulé conserve 2 500, le journal reste présent et le verrou reste détenu. Après le retour des écritures, `tick()` renvoie encore `None` car le contrôleur est fermé. Le garde attend le verrou jusqu’à sa libération ou la mort du processus. Le drapeau `handoff_pending` ne couvre que la désactivation du module, alors que `status().releasing` signale aussi cet échec.

Reproduction depuis la racine avec Python et les doublures des tests, sans accès matériel.

```python
import sys
sys.path.insert(0, "tests")
from test_fan_control import FanControlTests, patch

t = FanControlTests()
t.setUp()
try:
    fan = t.fan
    fan.update({"enabled": True, "mode": "fixed", "fixedRpm": 2500})
    with patch.object(fan, "_ec", side_effect=t.ignore_fan_override_write):
        fan.close()
    print(t.override_rpm(), fan.lease is not None, fan.ownership.exists(), fan.tick())
finally:
    t.doCleanups()
```

Le garde systemd est lancé avant la première écriture. Il attend sur un verrou bloquant et tente trois fois la récupération en cas d’erreur d’E/S. Il respecte les consignes étrangères. Une panne persistante peut donc laisser la restitution non confirmée. Dans [Plugin._unload](../backend/main.py), la fermeture du ventilateur attend actuellement les autres opérations de nettoyage, dont OGUI. Le test existant de déchargement impose cet ordre.

**Correction prioritaire proposée.** Soumettre la fermeture dès le début du déchargement. Après les tentatives locales, céder le verrou au garde si la fermeture est définitive, conserver le journal jusqu’à confirmation et interdire toute nouvelle écriture du contrôleur fermé. Tester aussi le cas où le garde n’a pas pu démarrer. Conserver les nouvelles tentatives locales lors d’une simple désactivation. Vérifier la valeur du registre de commande et la disparition du journal. Le régime réel peut rester élevé sous contrôle du firmware.

## 2. Activité périodique

Les périodes sont celles du code. Les durées d’E/S et le traitement des événements peuvent les allonger. Elles ne mesurent pas la consommation CPU.

| Composant | Activité observée dans le code | Évolution proposée |
|---|---|---|
| [OGUI](../ogui-extension/plugin.gd) et [Boost](../ogui-extension/cpu_boost.gd) | Toutes les 250 ms, vérification de l’archive, de la veille, des requêtes et de la politique CPU. Écriture de statut chaque seconde en régime stable. Contrôle du propriétaire CPU mis en cache 1 s. | Étudier une notification locale authentifiée des requêtes et changements de politique. Adapter ensemble la preuve de vie et le lecteur de statut. Conserver la détection de disparition de Decky. |
| [Relais natif](../backend/relay.py) avec boutons | Toutes les 500 ms, propriétaire InputPlumber et nom du profil via sd-bus, même sans pression. Le clavier utilise aussi une attente sur descripteur. | Vérifier les signaux réellement émis sur changement de profil et redémarrage du service. S’abonner avant la première lecture. Garder une vérification de secours si les signaux sont incomplets. |
| [Superviseur](../backend/main.py) | Événement reconnect ou délai de 5 s. Même sans module concerné, réveil avant le test d’inactivité. Sinon vérification de cible, du profil, du DSU et du gyro selon l’état. | Réveiller sur changement de cible, événement HID, reprise, sortie du relais et échéance de reprise sur erreur. Exploiter la fin de stdout dans _read et le tube de statut DSU. Préserver la lecture indépendante de la cible réelle. |
| [Bouton marche](../backend/power_button.py) | Lecture des horloges toutes les 2 s. Les commandes systemctl sont limitées à la reprise, avec au plus deux intervalles de mesure de 3 s. | Tester le signal de reprise logind, avec repli si l’abonnement échoue. |
| [Profils](../src/game-profile.tsx) | Notifications Steam et lecture locale de RunningApps toutes les 2 s tant que les profils sont actifs, même sans jeu. Les doublons sont filtrés avant RPC. | Valider une notification du magasin Steam couvrant aussi les raccourcis et les lancements manqués avant de retirer le rattrapage. |
| [Ventilation](../backend/fan_control.py) | Échantillonnage toutes les 3 s si actif ou restitution à traiter. Sinon attente sans échéance. Vérification périodique de la consigne tous les dix cycles actifs. | Garder la surveillance thermique, y compris à régime fixe. Envoyer la télémétrie disponible à l’interface. |
| [Interface Decky](../src/index.tsx) | État toutes les secondes tant que le composant est monté. Autre intervalle de 1 s pendant certaines restitutions. Relance d’initialisation chaque seconde en cas d’échec sans cache. | Publier les changements d’état avec une révision, relire à l’ouverture et à la reconnexion. Vérifier le démontage réel du panneau sous Steam. |
| Vues spécialisées | Ventilation 3 s selon la vue et l’état, DPI 4 s, test gyro 50 ou 250 ms. | Limiter les lectures à la vue visible et garder l’échantillonnage interactif pendant le test. |
| [Filtre Steam](../backend/steam_controller_filter.py) | Attente du PID Steam avec délai de 2 s, repli à 250 ms selon l’erreur. Peut durer toute la session si une modification attend la fermeture. | Combiner la fin du PID et les notifications du répertoire de configuration. |
| [Restauration gyro](../backend/handle_gyro.py) | Après déchargement, nouvel essai toutes les 5 s sans limite si les capteurs restent indisponibles et le jeton valide. | Écouter les reconnexions HID et l’annulation du jeton, avec reprise espacée sur erreur d’E/S. |

Le projet distinct [SteamOverlayGuard](../SteamOverlayGuard/src/index.tsx) lit les menus toutes les 40 ms et renouvelle son état actif toutes les 500 ms. À traiter séparément si installé.

**Appels busctl.** Le chemin stable du relais utilise deux lectures sd-bus par cycle. Le superviseur tente sd-bus avant le repli vers [targets.py](../backend/targets.py). Une cible absente ou ambiguë peut provoquer une seconde exploration par busctl à chaque cycle. Distinguer une bibliothèque indisponible d’une réponse métier valide mais ambiguë. Compter les replis par motif avant modification. Les chargements et restaurations de profil utilisent aussi busctl, avec des vérifications à conserver. Aucun comptage réel des lancements de busctl n’a été effectué.

## 3. Processus et reprise

Sur la Legion, un seul relais natif observé, enfant direct du processus du plugin. Un garde de ventilation actif et un journal présent. Les 60 commutations volontaires du relais en 10 s incluent les attentes d’E/S. Elles ne permettent de déduire ni le nombre d’interrogations ni le coût CPU. Aucun déchargement provoqué.

Le relais et le DSU arment un signal de mort du parent et revérifient son PID. L’arrêt normal attend le relais jusqu’à 12 s avant arrêt forcé, puis la récupération native peut attendre 15 s supplémentaires. Ces délais dépassent le budget de 5 s indiqué dans le commentaire de handle_gyro.py. Les tâches systemd de récupération et de vérification de désinstallation sont intentionnelles. Les distinguer des enfants survivants par leur rôle, leur journal et leur condition de sortie.

Les vibrations attendent les événements HID, OGUI utilise inotify côté Python, les anneaux utilisent les notifications Steam et une attente asyncio. Dans les sources DSU archivées, le flux HID attend les données avec poll bloquant et un délai de 1 s. Les reconnexions utilisent des délais progressifs. Le binaire n’a pas été instrumenté.

**Reprise.** Les composants ont des déclencheurs indépendants. Steam peut relancer le RGB immédiatement. Le backend RGB attend 3 s après le dernier signal matériel puis réessaie si nécessaire. Les vibrations attendent 4 s de calme. La manette est vérifiée après 4 s puis, si nécessaire, après 3 et 5 s supplémentaires. Le superviseur et le ventilateur suivent leurs propres échéances. Aucun ordre global garanti. Une détection de reprise commune devrait invalider les caches, laisser la sécurité thermique autonome, attendre la cible réelle avant de confirmer le gyro et relire le jeu courant après chaque attente. Éviter de bloquer le RGB ou la ventilation sur OGUI.

## 4. Profils, diagnostic et validation

Les [trois tests de notifications Steam](../tests/test_game_profile_events.cjs) couvrent un changement rapide vers un raccourci, une disparition sans notification et plusieurs instances avec chevauchement. Le retrait silencieux exige 4 s d’absence après la première observation, soit environ 4 à 6 s avec le minuteur actuel. Si RunningApps est indisponible et que la notification manque, aucun de ces deux chemins ne détecte la sortie. Les tests simulent Steam et ne sollicitent pas la console.

Commandes de contrôle locales

```sh
python3 -m unittest discover -s tests
node --test tests/test_game_profile_events.cjs tests/test_steam_rgb.cjs tests/test_update.cjs
```

Résultats de l’audit sur Windows — 154 tests Python réussis, un ignoré pour verrouillage POSIX, cinq contrôles Node réussis.

Pour le diagnostic, conserver les dernières transitions avec heure monotone, origine, état demandé, état vérifié, motif de nouvelle tentative et résultat de restitution. Compter les réveils par origine et les replis busctl sans journaliser chaque cycle. Extraire d’abord de main.py la coordination de l’arrêt et ses délais, puis la supervision des événements. Garder le verrou de changement de profil et les tests de restauration pendant la séparation.

### Contrôles restant sur la Legion

1. Utiliser un seul contrôleur de ventilation. Vérifier température, régime et modes d’alimentation, désactivation, déchargement, reprise et disparition du garde après restitution confirmée.
2. Comparer les PID, unités transitoires, journaux de récupération et port UDP avant et après déchargement, rechargement et arrêt du jeu. Refaire le contrôle après reconnexion des manettes. Vérifier le flux DSU droit seul.
3. Tester un jeu Steam, un raccourci, leur chevauchement et un jeu sans profil, panneau fermé. Contrôler le retour aux préférences globales distinctes de Decky et OGUI.
4. Croiser les trois modes gyro et les trois cibles, détachement et rattachement, veille, bureau et redémarrage. Vérifier le retour Xbox One Elite vers DualSense Edge et la synchronisation RGB dans les deux sens.
5. Pour comparer le coût CPU, fixer la durée, le mode gyro, l’état du panneau et les modules actifs. Séparer le processus Decky, ses enfants, les unités transitoires et OGUI.
