# Confidentialité

> **Projet de texte, à relire par un juriste avant la mise en ligne.**

Cette page dit quelles données le site enregistre, pourquoi, et à qui écrire. Texte de référence : le règlement
général sur la protection des données (RGPD).

## Qui décide de ce qui est fait des données {#responsable}

Le site est édité par {{SITE_PUBLISHER}}. Pour toute question sur vos données : {{SITE_CONTACT_EMAIL}}

## Sans compte {#sans-compte}

Le site se consulte sans compte et ne mesure pas son audience. Tant que vous ne vous connectez pas à un compte, il
ne dépose aucun cookie.

Votre adresse IP n’est jamais enregistrée, ni dans la base de données ni dans les journaux de l’application. Pour
limiter les abus, le site en calcule une empreinte avec une clé secrète : seule cette empreinte est enregistrée.

## Si vous créez un compte {#compte}

Un compte n’est pas nécessaire pour faire une recherche. Pour en créer un, vous donnez une adresse électronique et
un pseudonyme : le site vous envoie un lien, et le compte est créé quand vous l’ouvrez. Il n’y a pas de mot de
passe. Le site enregistre :

- votre adresse électronique, chiffrée. Elle sert seulement à vous envoyer les liens de connexion que vous
  demandez. Elle n’est jamais publiée : seule la page [Mon compte](/compte) vous la montre, quand vous êtes
  connecté. Pour retrouver votre compte quand vous demandez un lien, le site garde aussi une empreinte de
  l’adresse, calculée avec une clé secrète ;
- votre pseudonyme, qui sera affiché avec vos contributions ;
- la version des conditions d’utilisation que vous avez acceptée, et la date ;
- pour chaque lien de connexion demandé : sa date, la date à laquelle il a servi, et l’empreinte de la connexion
  qui l’a demandé, pour limiter le nombre de liens envoyés. Si votre adresse a déjà reçu trop de liens, aucun lien
  n’est envoyé : la demande ne garde que sa date et l’empreinte de la connexion, sans votre adresse ni aucun lien
  avec votre compte, et ne sert qu’à limiter les demandes de cette connexion ;
- pour chaque session : sa date d’ouverture, sa date de fin et, si vous vous êtes déconnecté, la date de la
  déconnexion ;
- dans le journal des actions du site : la création du compte, chaque téléchargement de vos données, chaque
  changement de votre page publique, vos contributions et vos recours, et la suppression du compte, sans votre
  adresse ni ce que vous avez écrit.

Si l’équipe vous donne le rôle d’import (pour envoyer un fichier de propos, voir plus bas), le site l’enregistre
avec votre compte, et son journal note la date où il est donné ou retiré, avec le seul nom du rôle.

Quand vous ouvrez un lien de connexion, le site dépose un cookie de session. Il sert seulement à vous reconnaître
quand vous êtes connecté : votre navigateur l’envoie avec chaque demande faite au site, mais le site ne le lit que
pour les demandes de votre compte et de vos contributions (et, pour un compte de la modération, pour ses
décisions). Il ne sert pas à mesurer l’audience et il n’est envoyé à aucun autre site. Il
est effacé quand vous vous déconnectez.

Le courriel qui porte le lien ne contient rien d’autre que ce lien et des explications.

Sur la page [Mon compte](/compte), vous pouvez voir votre adresse, votre pseudonyme et la version des conditions
acceptée ; télécharger dans un fichier ces données, vos liens de connexion, vos sessions, vos contributions (ce que
chacune proposait, son état, le résultat de ses vérifications et les décisions de la modération à son sujet), vos
recours et les actions faites par votre compte, notées dans le journal (sans les empreintes, calculées avec une clé
secrète du site) ; vous déconnecter et supprimer
votre compte. La suppression efface votre adresse, ferme vos sessions et supprime vos liens de
connexion. Ce que vous avez contribué reste publié, sous un pseudonyme anonyme ; une contribution qui attendait
encore ses vérifications ou une décision de la modération est retirée, comme un recours qui attendait sa réponse. L’acceptation des conditions d’utilisation est gardée avec ce pseudonyme
anonyme. Votre ancien pseudonyme ne sera jamais donné à quelqu’un d’autre : pour cela, le site en garde une empreinte,
calculée avec une clé secrète, qui ne permet pas de le retrouver.

## Quand vous faites une recherche {#recherche}

Le site enregistre l’hypothèse que vous avez écrite, la personne choisie, les passages trouvés avec leur classement,
ainsi que l’empreinte décrite plus haut. Cela sert à afficher le résultat, à le partager par son lien et à limiter
le nombre de recherches par connexion. Tant que la recherche est gardée, une personne de la modération peut lire
l’hypothèse à côté d’un retour sur le classement d’un de ses passages (voir la section suivante).

Le classement est fait par un modèle installé sur le serveur du site : votre hypothèse et les passages examinés ne
sont transmis à aucun autre service. Le modèle en service est nommé sur la page [Méthodologie](/methodologie).

Le titre d’une page de résultat ne contient jamais l’hypothèse, et ces pages ne sont pas proposées aux moteurs de
recherche.

## Quand vous dites qu’un classement vous semble faux {#retour}

Le site enregistre le classement que vous proposez et votre commentaire, si vous en écrivez un. Rien n’est
enregistré sur vous. Le commentaire n’est jamais publié : n’y mettez aucune donnée personnelle.

Une personne de la modération lit chaque retour, avec le passage, le classement affiché, la méthode qui l’a donné
et, si la recherche est encore gardée, l’hypothèse. Elle le relit une fois : elle le garde pour l’évaluation du
classement, ou le classe sans suite, ce qui efface aussitôt le commentaire. Un retour gardé peut servir à écrire un
cas d’évaluation avec le passage et le classement corrigé, jamais avec votre commentaire.

## Quand vous signalez un contenu {#signalement}

Le [formulaire de signalement](/signaler) enregistre :

- le contenu signalé, le motif choisi et votre explication ;
- votre nom et votre adresse électronique, si vous les donnez. Ils sont obligatoires quand le motif est un contenu
  illicite, facultatifs sinon ;
- l’empreinte décrite plus haut, pour limiter le nombre de signalements par connexion.

Votre adresse électronique est enregistrée chiffrée. Elle sert à vous envoyer un accusé de réception, qui ne
reprend rien de ce que vous avez écrit, puis la décision prise sur votre signalement. Votre signalement n’est
jamais publié. Votre nom et votre adresse sont lus par les personnes chargées de la modération, et chaque lecture
est notée dans un journal. Ils ne sont jamais donnés à la personne qui a proposé le contenu signalé.

## Quand vous demandez un droit de réponse {#droit-de-reponse}

Le [formulaire de droit de réponse](/droit-de-reponse) enregistre votre nom, votre qualité (la personne à qui les
propos sont attribués, ou une personne qui la représente), votre adresse électronique, le texte de votre réponse et
l’empreinte décrite plus haut.

Votre adresse électronique est enregistrée chiffrée. Elle sert à vous répondre et à vérifier qui fait la demande.
Si la réponse est publiée, la page de la prise de parole montre son texte, votre qualité et la date de
publication. Votre nom et votre adresse ne sont pas affichés.

## Quand vous proposez un propos {#contribution}

Une proposition enregistre les mots proposés, la personne qu’ils citent, l’adresse de leur source, la date de
l’envoi et votre compte. Pour la vérifier, le site lit la page de la source et en garde une copie privée, telle
qu’elle a été reçue : elle sert seulement à vérifier la citation, ou à la faire relire par une personne. Cette
copie n’est jamais publiée : seules les personnes chargées de la modération la lisent, pour décider une proposition
que la vérification automatique n’a pas pu confirmer. Elle peut contenir des informations sur
d’autres personnes que celle citée (l’auteur d’un article, par exemple), mais rien sur vous. Vous voyez, pour
chaque proposition, les vérifications faites et leur résultat, jamais le contenu de la page.

Quand une personne de la modération décide votre proposition (la publier ou la refuser), ou masque ou retire un
propos publié grâce à vous, la décision vous est envoyée par courriel, avec les faits constatés, la règle appliquée
et, si elle peut être contestée, la date limite pour le faire ; vous la lisez aussi sur la page de la proposition.
Le site garde la décision avec la proposition, et note dans son journal l’heure où le courriel est parti.

Si vous contestez une décision, le site enregistre votre explication avec la décision contestée et la date. Seules
les personnes chargées de la modération la lisent ; vous la retrouvez dans vos données téléchargées, et sur la page
de la proposition tant qu’elle concerne la dernière décision prise. Elle n’est jamais publiée ni notée dans un
journal. La réponse vous est envoyée comme une
décision.

Une proposition de personne enregistre son nom, la raison pour laquelle c’est une personnalité publique, l’adresse
d’une page qui le montre, son identifiant Wikidata s’il est connu, la date de l’envoi et votre compte. Elle n’est
pas publiée : une personne de la modération l’examine sur sa fiche Wikidata, lue au moment de décider. Si elle
l’ajoute, la personne est présentée sur le site sous un des noms que Wikidata lui donne, avec les informations
publiques de cette fiche ; la décision vous est envoyée comme pour un propos. Si elle la refuse, rien n’est publié à
son sujet.

Un fichier de propos envoyé avec le rôle d’import n’est pas gardé : le site le lit, puis enregistre seulement ses
lignes validées, la licence déclarée, la date de l’envoi et votre compte, comme un **lot**. Si le fichier est
refusé, rien n’en est enregistré. Pour vérifier le lot, le site tire au hasard quelques lignes et lit leurs pages,
sans en garder de copie ; il enregistre le tirage et le résultat de chaque vérification. Ce tirage ne vous est pas
montré, ni dans vos données téléchargées. Les décisions sur un lot (acceptation, refus, retrait) vous sont envoyées
et se contestent comme celles sur une proposition. Un lot accepté publie ses propos sous votre pseudonyme, avec la
licence déclarée ; vos données téléchargées contiennent le lot, ses décisions et les propos qu’il a publiés.

Votre page publique de contributeur, à l’adresse /contributeur/ suivie de votre pseudonyme, montre votre
pseudonyme, le mois de votre inscription, le nombre de vos propos publiés et de ceux que la modération a masqués ou
retirés, et la liste des propos publiés grâce à vous. Ce qui attend une vérification, ce qui a été refusé et ce que
vous avez retiré n’y figurent pas. Après la suppression de votre compte, elle montre le pseudonyme anonyme, sans
date d’inscription. Elle est publique par défaut ; vous pouvez la masquer, et la montrer de nouveau, depuis la page
[Mon compte](/compte). Masquée, elle n’est plus montrée à personne ; les propos publiés grâce à vous restent sur le
site et nomment toujours votre pseudonyme.

## Les personnalités dont le site montre les propos {#personnalites}

Le site enregistre des propos tenus en public par des personnalités publiques, avec leur source, et des
informations publiques sur ces personnes : nom, partis et fonctions repris de Wikidata, et leurs comptes X. Les
comptes X que nous avons vérifiés nous-mêmes viennent de notre registre ; ceux que donne seulement Wikidata sont
montrés comme non vérifiés. Le classement d’un passage est enregistré avec la recherche qui l’a demandé : il vaut
pour une hypothèse et pour ce passage. Le site ne tient pas de fiche des positions d’une personne.

Une personne concernée peut [signaler un contenu](/signaler), demander un [droit de réponse](/droit-de-reponse) ou
écrire à l’adresse de contact.

## Combien de temps les données sont gardées {#durees}

Ces durées sont proposées et en cours de validation par un juriste : elles peuvent changer avant l’ouverture du
site au public. Cette page est la seule à les indiquer.

- **Empreinte de votre adresse IP** (recherches et formulaires) : effacée après 30 jours.
- **Hypothèse saisie**, avec son résultat : supprimée après 12 mois.
- **Retour sur un classement** : supprimé après 12 mois, avec sa relecture par la modération. Son commentaire
  est effacé dès qu’il est classé sans suite.
- **Signalement**, avec le nom, l’adresse et l’explication de son auteur : supprimé 3 ans après la décision qui le
  clôt. Un signalement en cours d’examen n’est jamais supprimé.
- **Demande de droit de réponse** : une demande refusée est supprimée 3 ans après le refus. Une réponse publiée
  reste affichée à côté des propos ; 3 ans après sa publication, le nom, l’adresse et la vérification de la
  personne qui l’a envoyée sont effacés. Une demande en cours d’examen n’est jamais supprimée.
- **Décision de modération** (les faits retenus et la règle appliquée) : gardée après la suppression du
  signalement, pour pouvoir en rendre compte ; sa durée reste à fixer.
- **Recours** (votre explication, la décision contestée, la réponse) : supprimé 3 ans après la réponse. Un
  recours retiré, ou celui d’un compte supprimé, est supprimé à la purge suivante. Un recours en attente de
  réponse n’est jamais supprimé.
- **Lien de connexion** (et, pour une inscription, l’adresse et le pseudonyme en attente) : valable 15 minutes,
  puis supprimé le lendemain de son expiration.
- **Session** : 30 jours au plus ; supprimée le lendemain de sa fin, qu’elle ait expiré ou que vous vous soyez
  déconnecté.
- **Contribution** (les mots proposés, l’adresse de leur source, la date de l’envoi) : gardée avec les propos
  une fois publiés. Pour une contribution retirée ou refusée, la durée reste à fixer.
- **Lot de propos** (ses lignes validées, la licence, la date de l’envoi, le tirage de ses lignes vérifiées et leurs
  vérifications) : comme une contribution. Le fichier envoyé n’est jamais gardé.
- **Copie privée d’une page lue pour vérifier une contribution** : gardée 365 jours après sa lecture. Celle d’une
  contribution retirée ou refusée par la vérification automatique est supprimée à la purge suivante. Celle d’une
  contribution refusée par la modération est gardée jusqu’à deux jours après le dernier jour pour contester la
  décision (six mois après celle-ci), même au-delà de ces 365 jours ; si la décision est maintenue sur recours, elle
  est supprimée à la purge suivante. Celle d’une contribution refusée, rouverte par votre recours, est gardée
  jusqu’à la réponse, quel que soit son âge. Celle d’un propos publié suit la règle des 365 jours, même quand son
  masquage est contesté.
- **Compte** (adresse, pseudonyme, conditions acceptées) : gardé tant que vous ne le supprimez pas. À la
  suppression, l’adresse est effacée aussitôt et le pseudonyme remplacé par un pseudonyme anonyme ; seule une
  empreinte de l’ancien pseudonyme reste, sans limite de durée, pour qu’il ne soit jamais redonné. Aucune durée
  n’est fixée pour l’instant pour un compte inactif : elle le sera après relecture par un juriste.

Une purge efface ou supprime chaque jour les données qui ont atteint l’âge prévu. La base est sauvegardée chaque
jour, dans des fichiers chiffrés gardés 21 jours au plus : une donnée effacée de la base disparaît aussi des
sauvegardes au plus tard 21 jours après. Les journaux de l’application, qui ne contiennent ni adresse IP ni hypothèse,
sont effacés après 90 jours.

## Vos demandes {#demandes}

Pour consulter, faire corriger ou faire effacer des données qui vous concernent, écrivez à l’adresse de contact
indiquée en haut de cette page. La manière dont ces demandes sont traitées sera décrite ici après relecture par un
juriste.
