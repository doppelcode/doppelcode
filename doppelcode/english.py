"""Common English words (0.7.0b7). A word of a real name that is also one of these ("block", "first", "rate") is
shown by 'doppel translate' as information, not as a warning: it is in almost every request anyway, so it tells the
AI little about the project. A word that is not here ("falcon", "goertzel") stays a warning, and so does a phrase
that spells out a real name ("sample rate"), whatever its words."""

from __future__ import annotations

COMMON_ENGLISH: frozenset[str] = frozenset("""
a able about above accept access account across act action active actual actually add added address after again
against age ago agree ahead air all allow almost alone along already also always among amount an and another
answer any anyone anything anyway appear apply approach area around array art as ask at audio auto available
average avoid away back bad bar base basic be because become been before begin behind being below best better
between big bit black block blue board body book both bottom box break bring broken buffer build building but
button by call called can cannot card care carry case cause cell center central chain change channel char
character cheap check child choice choose circle city class clean clear click client clock close code cold color
column come common company compare complete computer condition connect connection control copy core correct cost
could count country course cover create current cut cycle daily data date day dead deal debug decide deep default
define delay delete depth design detail detect device did different digit direct direction do does done door
double down draw drive drop due during each early easy edge effect either else empty end enough enter entry
equal error even event ever every exact example except exist exit expect extra eye face fact fail false far fast
field figure file fill filter final find fine finish fire first fit fix flag flat float floor flow follow for
force form format forward found frame free from front full function future gain game gap general get give given
global go good group grow guard half hand handle happen hard has have head header health hear heart heavy height
help here hide high hit hold home hook host hot hour house how idea if image in include index info inner input
inside instead into is issue it item its job join just keep key kind know label large last late later layer
lead leave left length less let letter level light like limit line link list little live load local lock long
look loop lost low main major make man manager many map mark match max may mean measure member memory message
method middle might min minute miss mode model more most move much must name near need never new next nice no
node noise none normal not note nothing now number object of off offer often old on once one only open option
or order other out outer output over own owner packet page pair panel part pass past path pause peak people per
period phase pick piece place plain plan play point pool port position post power press price print problem
process program progress public pull push put quick quiet random range rate raw reach read ready real reason
receive record red reduce region release remove repeat reply report request reset rest result return right
ring room root round row rule run safe same sample save scale scan score screen search second section see seed
select self send sense set setting shape share shift short should show side sign signal simple since single size
skip slow small so some sort sound source space speed split stack stage start state status step still stop
store stream string strong structure such sum support switch system table tag take target task team test text
than that the their them then there these they thing think this those through time timer title to today
together token too tool top total track true try turn two type under unit until up update upper use used user
value very view voice volume wait walk want warning watch water way we week weight well what when where which
while white who whole why wide width will window with within without word work world would write wrong year yes
yet you zero
""".split())
