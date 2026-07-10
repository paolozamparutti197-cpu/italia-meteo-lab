# Metodi statistici e Climate Detective

## Statistiche descrittive

Le climatologie raggruppano per stazione, variabile e mese del calendario nel periodo scelto. Calcolano media, mediana, deviazione standard campionaria e percentili 1, 2, 5, 10, 90, 95, 98 e 99. Un gruppo sotto `minimum_samples` viene omesso: è preferibile un risultato mancante a una precisione fittizia.

L'anomalia è `osservato - media climatologica`; lo z-score divide l'anomalia per la deviazione standard. È informativo ma non implica una distribuzione normale. Il ranking è il numero di valori storici più estremi più uno. Il ritorno empirico usa la posizione di Weibull `(n+1)/rango`; non è un tempo di ritorno parametrico.

## Trend

- **Trend lineare:** pendenza OLS; sensibile a outlier e autocorrelazione.
- **Mann–Kendall:** tau di Kendall fra anno e valore medio annuale, test non parametrico di monotonicità. Il p-value non corregge automaticamente autocorrelazione o stagionalità residua.
- **Sen's slope:** mediana delle pendenze fra coppie; più robusta agli outlier.

I trend richiedono almeno tre anni distinti. Per studi pubblicabili servono test di omogeneità, gestione dei cambi stazione e correzione dell'autocorrelazione.

## Eventi

Il Detective usa il periodo climatologico configurato, normalmente 1991-2020,
e confronta ogni valore con i dati dello stesso mese. Non usa l'evento recente
per costruire la propria soglia. Sono richiesti almeno 20 valori di riferimento
nella configurazione operativa: se la storia non è sufficiente non viene emesso
un allarme.

Le code 95/98/99 e 5/2/1 determinano `notevole`, `raro` ed `eccezionale`; il
rango 1 diventa `potenzialmente record`, mai “record confermato”. Il rilevatore
analizza sia le osservazioni giornaliere recenti, sia gli indicatori mensili SCIA
successivi al periodo normale.

Le ondate di calore e freddo richiedono giorni realmente consecutivi oltre il
90° o sotto il 10° percentile mensile del periodo di riferimento. Gli accumuli
di pioggia su 2, 3, 5, 7, 10 e 30 giorni ricevono percentile e rango calcolati
sugli accumuli equivalenti della base climatica. Sono inoltre cercati episodi
piovosi persistenti e sequenze di almeno 30 giorni sotto 0,2 mm, purché non vi
siano giorni mancanti che spezzano la sequenza.

Ogni evento conserva affidabilità, cautela, riferimento, percentile, anomalia,
z-score, ranking e spiegazione. I record dell'anno in corso sono sempre definiti
potenziali e segnalano esplicitamente che l'anno può essere incompleto. Con serie
corte, non omogenee o non complete il risultato va trattato come segnalazione
esplorativa.

## Indici

Le soglie implementate sono gelo (`Tmin < 0`), ghiaccio (`Tmax < 0`), estate (`Tmax >= 25`), tropicale (`Tmax >= 30`), notte tropicale (`Tmin >= 20`), notte molto calda (`Tmin >= 25`) e conteggi pioggia 0,2/1/10/30/50/100 mm.
