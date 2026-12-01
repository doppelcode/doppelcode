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

# Common technical words (0.7.0b10): signal processing and audio, maths, crypto, files and data, networks,
# hardware and general programming. A name part that is one of these ("symbol", "frequency", "detection") is a
# hint in 'check' and information in 'translate', not a leak: almost every project in the field uses it. Never
# applied to sensitive_terms, nor to the parts of a project name that is a codename (Project.own_words).
TECHNICAL_WORDS: frozenset[str] = frozenset("""
absolute abort accumulator accuracy acoustic adapter adaptive adc addr algorithm alias align alignment alloc
allocate allocation alpha amplitude analog analysis analyze angle api append application arc archive arg args
argument arithmetic arrays ascii assert assign async attack attribute attenuation authenticate authentication
average axis backend backup band bandwidth bank batch baud beat bias binary bind bit bitrate bits blob blocks
bool boolean boot bound boundary bounds branch bridge broadcast bucket buf buffers bus byte bytes cache calc
calculate calculation calibrate calibration callback cancel capacity capture carrier cast certificate channels
char characters checksum chip chunk cipher ciphertext circuit class clamp classifier classify clip clock codec
coefficient coefficients coeff collect collection column columns command comment compare comparison compile
compiler complex component compress compression compute config configuration connect constant constants
container content context continuous conversion convert converter convolution coordinate core correlation
counter counters cpu crc crypt crypto cryptography cursor curve cutoff cycle cycles daemon dac database dataset
date datetime db debounce debug decay decimal decimate decimation decode decoder decrypt decryption default
define delay delete delimiter delta demo demodulate denominator density depth deque derivative descriptor
detect detection detector deviation device devices diagnostic dialog dict dictionary diff digest digital dim
dimension direct directory disable discrete disk dispatch display distance distribution divide divider dll dma
doc document domain dot double download driver dsp dummy dump duration dynamic echo edge element elements
embedded empty emulate enable encode encoder encoding encrypt encryption endian energy engine entropy entry
enum envelope environment epoch epsilon equation error errors estimate estimation evaluate event events
exception exec execute expand exponent export expression extension extract factor factory fade fault feature
features feedback fetch fft field fields fifo file filename files filter filters firmware flag flags float
flush folder font footer format formula fourier fraction fragment frame frames framework freq frequencies
frequency func function functions gain gate gateway gauss gaussian generate generator getter global gpio gpu
gradient graph grid group handler handshake hardware harmonic hash hashes header headers heap height hex
hidden histogram history hook host http https hz id identifier idle iir image impulse inc increment index
indices info init initial initialize inline input inputs insert instance instruction int integer integral
interface interpolate interpolation interrupt interval inverse invert io ip item items iterate iteration
iterator jitter json kernel key keys kilo label lag latency layer layout led length level levels lib library
limit limiter line linear lines link linker list listen listener lists literal load loader local locale
lock log logger logic login lookup loop loss low lowpass mac macro magnitude main manager mantissa map mapping
mask master math matrix max maximum mean measure measurement median memory merge mesh message messages meta
metadata method metric mic micro microphone middleware milli min minimum mix mixer mod mode model modem
modulate modulation module modules monitor mono motor mount msg multiply mutex name names native network
neural node nodes noise nominal norm normal normalize notch notify null num number numbers numeric object
objects octave offset op opcode operand operation operator optimize option options order origin oscillator
output outputs overflow overlap packet packets padding page param parameter parameters params parent parse
parser partial pass password patch path pattern payload peak peaks percent period periodic peripheral phase
pin pipe pipeline pitch pixel platform plot plugin pointer poll polynomial pool port position post power
precision predict prediction prefix preset pressure prime print priority private probability probe process
processor profile program project prompt property protocol proxy public pulse push qualifier quantize quantum
query queue radio radius ram random range rate ratio raw read reader receive receiver record recorder recursive
reference refresh register registers regression release remainder remote render repeat reply report request
resample reset resolution resource response result results resume retry return returns reverse rms root rotate
round router routine row rows rule runtime sample sampler samples sampling scale scan schedule scheduler schema
scope score script search secret sector seed segment select selector semaphore send sensor sequence sequences
serial serialize server service session setter settings setup shift sign signal signals signature sim sine
single sink size skip slave slice slot smooth snapshot socket sort source spec specific spectral spectrum speed split
square stack standard start state static statistics status stderr stdin stdout step stereo storage store
stream string strings struct structure sub subnet suffix sum summary swap switch symbol symbols sync syntax
system table tables tag tap target task tasks temp template temperature tensor terminal test tests text thread
threshold tick time timeout timer timestamp token tone trace track transaction transfer transform transmit
transmitter tree trigger trim tuple tuning type types uart uint unit units unpack update upload uri url usb
user utf util utils validate validation value values variable variance vector velocity verify version
vertex video view virtual voltage volume watchdog wave waveform weight weights width window word words worker
wrapper write writer xml zero zone
""".split())


def is_common_word(word: str) -> bool:
    """A common English or technical word, also in a simple inflected form ('samples', 'detected', 'inputs',
    'generating', 'frequencies'). The caller still treats the project's own words separately."""
    from .translate import _COMMON_PARTS
    w = word.lower()
    known = COMMON_ENGLISH | TECHNICAL_WORDS | _COMMON_PARTS
    if w in known:
        return True
    forms = []
    if w.endswith("ies"):
        forms.append(w[:-3] + "y")
    if w.endswith("es"):
        forms.append(w[:-2])
    if w.endswith("s"):
        forms.append(w[:-1])
    if w.endswith("ed"):
        forms += [w[:-2], w[:-1]]
    if w.endswith("ing"):
        forms += [w[:-3], w[:-3] + "e"]
    if w.endswith("ly"):
        forms.append(w[:-2])
    return any(f in known for f in forms if len(f) >= 3)
