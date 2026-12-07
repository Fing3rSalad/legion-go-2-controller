# Legion Go 2 Controller

Plugin Decky indépendant pour la Legion Go 2 sous Bazzite, avec InputPlumber 0.84 et les cibles Steam Deck Controller (deck-uhid) ou DualSense Edge (ds5-edge). Le relais a été testé avec les deux, y compris sans Steam Input en mode DualSense Edge. Non destiné à la Legion Go 1 ni à HHD.

L’interface suit la langue de Steam. Le français, l’anglais, l’allemand et l’espagnol sont disponibles. Les autres langues utilisent l’anglais.

## Prérequis

- Lenovo Legion Go 2 sous **Bazzite**, avec **Decky Loader** et la configuration **InputPlumber** de Bazzite.
- **OpenGamepadUI (OGUI)** pour changer de manette virtuelle. Installe l’extension OGUI facultative du plugin pour effectuer ce changement depuis Decky.

Le plugin est conçu pour Bazzite avec OpenGamepadUI. SteamOS, CachyOS et les autres distributions ne sont pas pris en charge. Certaines fonctions peuvent y être indisponibles.

## Installation

L’extension OpenGamepadUI facultative permet de choisir la manette virtuelle. Elle est retirée lors de la désinstallation de Legion Go 2 Controller dans Decky.

Pour migrer depuis **Legion Go 2 Gyro Selector**, désinstaller l’ancien nom dans Decky, puis installer le ZIP **Legion Go 2 Controller**. Le nouveau package utilise le même dossier de réglages et reprend la calibration existante. Si l’extension OGUI a été retirée pendant la transition, utiliser **Installer l’extension OGUI** puis **Relancer Steam**.

1. Dans le mode Jeu de Steam, ouvrir Decky Loader.
2. Dans les paramètres Decky, activer le mode développeur puis ouvrir l'onglet Développeur.
3. Choisir Install Plugin from ZIP puis sélectionner l'archive entière (ne pas décompresser).
4. Ouvrir Legion Go 2 Controller dans Decky. Le curseur propose Défaut, Droite, Gauche et Les deux.
5. Pour la première calibration, poser les deux contrôleurs : 5 secondes de préparation, 3 secondes de mesure.
6. Dans **Gyroscope**, choisir **Tester** pour ouvrir l’aperçu 3D. Quand les manettes sont détachées, l’animation suit la source sélectionnée. Les trois barres affichent les valeurs envoyées par le relais à la manette virtuelle. Le réglage Défaut restaure le routage d’origine.

Les préférences et la calibration sont conservées. Après une déconnexion en cours de jeu, le relais attend le retour du périphérique puis reprend avec la calibration enregistrée. Si OpenGamepadUI recharge son profil, le relais réapplique les règles IMU à ce profil. La reprise au démarrage de Decky est désactivée par défaut.

## Boutons du contrôleur gauche

Les menus Desktop (haut) et Page (bas) proposent F1 à F12, Inser, Fin, Échap, Tab et Par défaut. Par défaut, Page ouvre OpenGamepadUI. Guide + B reste disponible si Page est réaffecté. Les choix sont conservés au redémarrage, même avec le gyro en mode Défaut. Pour rétablir les actions d’origine, sélectionner Par défaut pour chaque bouton.
Le plugin nécessite les droits root (flag Decky root) pour accéder au périphérique HID en lecture et au bus système.
Le plugin applique les réglages à l’exécution sans modifier les pilotes, le firmware ni les services système. Éviter de lancer une autre instance du relais en parallèle.

## RGB des joysticks

La section propose les effets Statique, Pulsation, Chromatique et Arc-en-ciel. Elle partage l’effet, la luminosité et, selon l’effet, la couleur et la vitesse avec le menu **Personnalisation** de Steam lorsque son gestionnaire LED est disponible. Le plugin utilise le pilote `hid-lenovo-go` pour rétablir la luminosité précédente si elle retombe à zéro au réveil.

La détection de sortie de veille est adaptée de [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion), qui crédite [HueSync](https://github.com/honjow/HueSync) pour son implémentation RGB. Les notices figurent dans [LICENSE.LEGIONGO2COMPANION](LICENSE.LEGIONGO2COMPANION) et [LICENSE.HUESYNC](LICENSE.HUESYNC).

## Choix de la manette virtuelle

La section **Manette virtuelle** affiche la cible exposée par InputPlumber. Appuie sur **Installer l’extension OGUI**, puis sur **Relancer Steam**. Confirme pour fermer Steam et les jeux ouverts. Steam revient ensuite en mode Jeu. Lorsque l’extension répond, le curseur permet de choisir Xbox One Elite, DualSense Edge ou Steam Deck. OpenGamepadUI enregistre ce choix global et conserve les préférences propres à chaque jeu. Utilise OpenGamepadUI pour choisir d’autres types ou pour désactiver ou désinstaller l’extension.

La désinstallation de Legion Go 2 Controller entraîne le retrait de l’extension après quelques secondes. OpenGamepadUI conserve le dernier type de manette choisi. Une extension chargée par la v0.4.5 disparaît du menu OGUI à la prochaine relance du mode Jeu.

Xbox Elite suspend le relais. En revenant à une cible compatible, comme Steam Deck ou DualSense Edge, le relais reprend la sélection précédente s’il était actif.

## Fonctionnement

Les boutons, sticks et autres événements restent traités par InputPlumber. Le relais ajoute six règles IMU au profil actif pour écarter les événements natifs, puis injecte le gyro et l’accéléromètre sélectionnés comme événements Center, avec la variante D-Bus ad. Le roulis contribue à la visée quand la manette est attachée. Une manette détachée utilise le tangage et le lacet. En mode « Les deux », les mesures corrigées ont le même poids. Le mode Défaut restaure le profil d’origine.

Le profil d’origine est journalisé dans `/run` et restauré à l’arrêt. Si le relais a été interrompu brutalement, le mode Défaut restaure le profil temporaire que le plugin possède encore. Les profils qui définissent les manettes virtuelles ou contiennent déjà des règles IMU nécessitent de revenir à un profil OpenGamepadUI compatible.

## Dépannage

Le plugin ne remplace pas un profil Steam Input, et il nécessite une cible virtuelle exposant le gyro. En mode Bureau, si InputPlumber a sélectionné une cible Xbox à la place du contrôleur Steam Deck, restaurer deck-uhid d'abord. Tester avec Steam Input pour deck-uhid, ou sans Steam Input pour la DualSense Edge. Le serveur DSU n'est pas nécessaire; si un service DSU tourne indépendamment, ce plugin n'est pas prévu pour modifier ses données.

L’isolation du gyro droit a été vérifiée dans Roboquest avec Steam Input et dans Super Mario Odyssey sans Steam Input, y compris après reconnexion des manettes et sortie de veille.

## Crédits

Le code de ce plugin a été écrit par OpenAI Codex. Fing3rSalad a défini les fonctionnalités, guidé le développement, testé le plugin sur sa Legion Go 2 et maintient ce dépôt.

## Ventilateur

Le contrôle du ventilateur est désactivé par défaut. Dans **Ventilateur → Contrôle du ventilateur → Réglages**, tu peux modifier la courbe commune ou attribuer une courbe à chacun des quatre modes de puissance. Les réglages incluent le choix entre paliers et interpolation, le lissage et une vitesse fixe. Les modifications prennent effet après **Appliquer**. Utilise un seul outil de ventilation à la fois. Désactiver l’interrupteur rend le contrôle au micrologiciel.

Le moteur reprend du code GPLv3 de [LeGo2 Fan Control](https://github.com/Rodpad/LeGo2-Fan-Control), créé par Luke Cama (Rodpad), et du [fork de codingadventures](https://github.com/codingadventures/LeGo2-Fan-Control/tree/fe4c2023287856720f0c6c57dd73e866c7292a32). Undervoltologist a contribué à la rétro-ingénierie du contrôleur embarqué. Cette intégration adapte le cycle de vie, la détection du réveil et la protection thermique.

Le plugin combiné est distribué sous [GPLv3](LICENSE), avec la [notice MIT d’origine](LICENSE.MIT) et les notices des composants tiers. Le ZIP d’installation contient les sources correspondantes et les scripts de compilation.

## Construction

npm ci --legacy-peer-deps
npm run build

Le protocole HID utilise les offsets documentés par le projet LegionGo2Companion; implémentation indépendante, conversion contrôlée par mesures de calibration natives.
