select count(*) as matches
from eingangsrg e
join adstamm a on a.adnr = e.lieferant;

SELECT *
FROM public.eingangsrg
WHERE "Zahlungslauf" != 0


SELECT count(*)
FROM public.zahlungslauf

SELECT *
FROM public.zahlungslauf

SELECT count(*)
FROM public.adstamm

select e.rgnummer, e.lieferant, a."Name", e.rgdatum, e.bezahltdatum
from eingangsrg e
join adstamm a on a.adnr = e.lieferant
limit 20;

select count(*) as zl_matches
from eingangsrg e
join zahlungslauf z on z."Zahlungslaufnr" = e."Zahlungslauf" AND z."Zahlungslaufnr" != 0;

SELECT COUNT(DISTINCT projektnummer) AS count_projektnummer
FROM public.kd


SELECT COUNT(DISTINCT "Projektnummer") AS count_projektnummer
FROM public.textkopf

SELECT COUNT(DISTINCT t1.projektnummer) AS matching_count
FROM public.kd t1
INNER JOIN public.textkopf t2
ON t1.projektnummer = t2."Projektnummer";