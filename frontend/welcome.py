"""The welcome screen shown once when the dashboard opens.

Pure HTML and CSS: an overlay above the page that removes itself, so the
register loads BEHIND it and nothing waits for the animation. It is drawn once
per browser tab (the flag lives in session_state) and never again on a rerun.

The map is a dotted silhouette on purpose - it draws no border between
countries. The dots and the market positions are geometry from Natural Earth
(public domain); which markets light up comes from the register.
"""
import base64
import html
import math
import pathlib
import time

# The firm's logo with a transparent background. Its letters are navy, which
# would vanish on this navy page, so this file carries them in white.
LOGO = pathlib.Path(__file__).resolve().parent.parent / "assets" / "africinvest_logo_reversed.png"

HOLD_SECONDS = 5.0      # how long the welcome stays before the page appears
EXIT_SECONDS = 1.2      # the sweep that uncovers the page

TITLE = "Macro Risk Analysis Dashboard"
OWNER = "Kalthoum Sammari"
OWNER_ROLE = "Chief of Risk, AfricInvest"
DEVELOPER = "Wadii Selmane"

NAVY, BURGUNDY, GREEN, ORANGE = "#00205C", "#7A0A28", "#0B6B50", "#E0651C"
_LIGHT = ("#FFFFFF", "#F2A365", "#5FC7A4", "#E58AA0")   # the logo's colours, lifted for navy

_TUNIS = (362, 18)      # the light starts from Tunis
_RINGS = (
    "M309 23h0M324 23h0M338 23h0M353 23h0M316 37h0M331 37h0M346 37h0M360 37h0M324 50h0M338 50h0M353 50h0M331 64h0M346 64h0M360 64h0M374 64h0M389 64h0M353 77h0M367 77h0",
    "M280 23h0M295 23h0M244 37h0M258 37h0M273 37h0M287 37h0M302 37h0M251 50h0M266 50h0M280 50h0M295 50h0M309 50h0M258 64h0M273 64h0M287 64h0M302 64h0M316 64h0M403 64h0M266 77h0M280 77h0M295 77h0M309 77h0M324 77h0M338 77h0M382 77h0M396 77h0M411 77h0M425 77h0M273 91h0M287 91h0M302 91h0M316 91h0M331 91h0M346 91h0M360 91h0M374 91h0M389 91h0M403 91h0M418 91h0M432 91h0M447 91h0M280 104h0M295 104h0M309 104h0M324 104h0M338 104h0M353 104h0M367 104h0M382 104h0M396 104h0M411 104h0M425 104h0M440 104h0M302 118h0M316 118h0M331 118h0M346 118h0M360 118h0M374 118h0M389 118h0M403 118h0M418 118h0M432 118h0M324 132h0M338 132h0M353 132h0M367 132h0M382 132h0M396 132h0",
    "M200 37h0M215 37h0M229 37h0M193 50h0M208 50h0M222 50h0M237 50h0M200 64h0M215 64h0M229 64h0M244 64h0M476 64h0M490 64h0M193 77h0M208 77h0M222 77h0M237 77h0M251 77h0M469 77h0M483 77h0M498 77h0M512 77h0M527 77h0M200 91h0M215 91h0M229 91h0M244 91h0M258 91h0M461 91h0M476 91h0M490 91h0M505 91h0M519 91h0M208 104h0M222 104h0M237 104h0M251 104h0M266 104h0M454 104h0M469 104h0M483 104h0M498 104h0M512 104h0M215 118h0M229 118h0M244 118h0M258 118h0M273 118h0M287 118h0M447 118h0M461 118h0M476 118h0M490 118h0M505 118h0M222 132h0M237 132h0M251 132h0M266 132h0M280 132h0M295 132h0M309 132h0M411 132h0M425 132h0M440 132h0M454 132h0M469 132h0M483 132h0M498 132h0M244 145h0M258 145h0M273 145h0M287 145h0M302 145h0M316 145h0M331 145h0M346 145h0M360 145h0M374 145h0M389 145h0M403 145h0M418 145h0M432 145h0M447 145h0M461 145h0M476 145h0M490 145h0M251 159h0M266 159h0M280 159h0M295 159h0M309 159h0M324 159h0M338 159h0M353 159h0M367 159h0M382 159h0M396 159h0M411 159h0M425 159h0M440 159h0M454 159h0M469 159h0M273 172h0M287 172h0M302 172h0M316 172h0M331 172h0M346 172h0M360 172h0M374 172h0M389 172h0M403 172h0M418 172h0M432 172h0M447 172h0M461 172h0M295 186h0M309 186h0M324 186h0M338 186h0M353 186h0M367 186h0M382 186h0M396 186h0M411 186h0M425 186h0M331 199h0M346 199h0M360 199h0M374 199h0M389 199h0",
    "M171 64h0M186 64h0M164 77h0M179 77h0M541 77h0M570 77h0M585 77h0M171 91h0M186 91h0M534 91h0M548 91h0M563 91h0M577 91h0M150 104h0M164 104h0M179 104h0M193 104h0M527 104h0M541 104h0M556 104h0M570 104h0M585 104h0M157 118h0M171 118h0M186 118h0M200 118h0M519 118h0M534 118h0M548 118h0M563 118h0M577 118h0M150 132h0M164 132h0M179 132h0M193 132h0M208 132h0M512 132h0M527 132h0M541 132h0M556 132h0M570 132h0M157 145h0M171 145h0M186 145h0M200 145h0M215 145h0M229 145h0M505 145h0M519 145h0M534 145h0M548 145h0M563 145h0M179 159h0M193 159h0M208 159h0M222 159h0M237 159h0M483 159h0M498 159h0M512 159h0M527 159h0M541 159h0M556 159h0M186 172h0M200 172h0M215 172h0M229 172h0M244 172h0M258 172h0M476 172h0M490 172h0M505 172h0M519 172h0M534 172h0M548 172h0M193 186h0M208 186h0M222 186h0M237 186h0M251 186h0M266 186h0M280 186h0M440 186h0M454 186h0M469 186h0M483 186h0M498 186h0M512 186h0M527 186h0M200 199h0M215 199h0M229 199h0M244 199h0M258 199h0M273 199h0M287 199h0M302 199h0M316 199h0M403 199h0M418 199h0M432 199h0M447 199h0M461 199h0M476 199h0M490 199h0M505 199h0M519 199h0M222 213h0M237 213h0M251 213h0M266 213h0M280 213h0M295 213h0M309 213h0M324 213h0M338 213h0M353 213h0M367 213h0M382 213h0M396 213h0M411 213h0M425 213h0M440 213h0M454 213h0M469 213h0M483 213h0M498 213h0M244 227h0M258 227h0M273 227h0M287 227h0M302 227h0M316 227h0M331 227h0M346 227h0M360 227h0M374 227h0M389 227h0M403 227h0M418 227h0M432 227h0M447 227h0M461 227h0M476 227h0M490 227h0M266 240h0M280 240h0M295 240h0M309 240h0M324 240h0M338 240h0M353 240h0M367 240h0M382 240h0M396 240h0M411 240h0M425 240h0M440 240h0M454 240h0M469 240h0M287 254h0M302 254h0M316 254h0M331 254h0M346 254h0M360 254h0M374 254h0M389 254h0M403 254h0M418 254h0M432 254h0",
    "M599 77h0M592 91h0M606 91h0M599 104h0M128 118h0M142 118h0M592 118h0M121 132h0M135 132h0M585 132h0M599 132h0M113 145h0M128 145h0M142 145h0M577 145h0M592 145h0M606 145h0M106 159h0M121 159h0M135 159h0M150 159h0M164 159h0M570 159h0M585 159h0M599 159h0M614 159h0M113 172h0M128 172h0M142 172h0M157 172h0M171 172h0M563 172h0M577 172h0M592 172h0M606 172h0M621 172h0M121 186h0M135 186h0M150 186h0M164 186h0M179 186h0M541 186h0M556 186h0M570 186h0M585 186h0M599 186h0M128 199h0M142 199h0M157 199h0M171 199h0M186 199h0M534 199h0M548 199h0M563 199h0M577 199h0M592 199h0M135 213h0M150 213h0M164 213h0M179 213h0M193 213h0M208 213h0M512 213h0M527 213h0M541 213h0M556 213h0M570 213h0M585 213h0M142 227h0M157 227h0M171 227h0M186 227h0M200 227h0M215 227h0M229 227h0M505 227h0M519 227h0M534 227h0M548 227h0M563 227h0M577 227h0M164 240h0M179 240h0M193 240h0M208 240h0M222 240h0M237 240h0M251 240h0M483 240h0M498 240h0M512 240h0M527 240h0M541 240h0M556 240h0M570 240h0M171 254h0M186 254h0M200 254h0M215 254h0M229 254h0M244 254h0M258 254h0M273 254h0M447 254h0M461 254h0M476 254h0M490 254h0M505 254h0M519 254h0M534 254h0M548 254h0M193 267h0M208 267h0M222 267h0M237 267h0M251 267h0M266 267h0M280 267h0M295 267h0M309 267h0M324 267h0M338 267h0M353 267h0M367 267h0M382 267h0M396 267h0M411 267h0M425 267h0M440 267h0M454 267h0M469 267h0M483 267h0M498 267h0M512 267h0M527 267h0M215 281h0M229 281h0M244 281h0M258 281h0M273 281h0M287 281h0M302 281h0M316 281h0M331 281h0M346 281h0M360 281h0M374 281h0M389 281h0M403 281h0M418 281h0M432 281h0M447 281h0M461 281h0M476 281h0M490 281h0M505 281h0M519 281h0M237 294h0M251 294h0M266 294h0M280 294h0M295 294h0M309 294h0M324 294h0M338 294h0M353 294h0M367 294h0M382 294h0M396 294h0M411 294h0M425 294h0M440 294h0M454 294h0M469 294h0M483 294h0M498 294h0M258 308h0M273 308h0M287 308h0M302 308h0M316 308h0M331 308h0M346 308h0M360 308h0M374 308h0M389 308h0M403 308h0M418 308h0M432 308h0M447 308h0M461 308h0M309 322h0M324 322h0M338 322h0M353 322h0M367 322h0M382 322h0M396 322h0M411 322h0M425 322h0",
    "M99 172h0M106 186h0M614 186h0M628 186h0M99 199h0M113 199h0M606 199h0M621 199h0M106 213h0M121 213h0M599 213h0M614 213h0M628 213h0M643 213h0M99 227h0M113 227h0M128 227h0M592 227h0M606 227h0M621 227h0M636 227h0M650 227h0M106 240h0M121 240h0M135 240h0M150 240h0M585 240h0M599 240h0M614 240h0M628 240h0M643 240h0M99 254h0M113 254h0M128 254h0M142 254h0M157 254h0M563 254h0M577 254h0M592 254h0M606 254h0M621 254h0M636 254h0M106 267h0M121 267h0M135 267h0M150 267h0M164 267h0M179 267h0M541 267h0M556 267h0M570 267h0M585 267h0M599 267h0M614 267h0M628 267h0M113 281h0M128 281h0M142 281h0M157 281h0M171 281h0M186 281h0M200 281h0M534 281h0M548 281h0M563 281h0M577 281h0M592 281h0M606 281h0M135 294h0M150 294h0M164 294h0M179 294h0M193 294h0M208 294h0M222 294h0M512 294h0M527 294h0M541 294h0M556 294h0M570 294h0M585 294h0M599 294h0M142 308h0M157 308h0M171 308h0M186 308h0M200 308h0M215 308h0M229 308h0M244 308h0M476 308h0M490 308h0M505 308h0M519 308h0M534 308h0M548 308h0M563 308h0M577 308h0M164 322h0M179 322h0M193 322h0M208 322h0M222 322h0M237 322h0M251 322h0M266 322h0M280 322h0M295 322h0M440 322h0M454 322h0M469 322h0M483 322h0M498 322h0M512 322h0M527 322h0M541 322h0M556 322h0M186 335h0M200 335h0M215 335h0M229 335h0M244 335h0M258 335h0M273 335h0M316 335h0M331 335h0M346 335h0M360 335h0M374 335h0M389 335h0M403 335h0M418 335h0M432 335h0M447 335h0M461 335h0M476 335h0M490 335h0M505 335h0M519 335h0M534 335h0M548 335h0M237 349h0M324 349h0M338 349h0M353 349h0M367 349h0M382 349h0M396 349h0M411 349h0M425 349h0M440 349h0M454 349h0M469 349h0M483 349h0M498 349h0M512 349h0M527 349h0M360 362h0M374 362h0M389 362h0M403 362h0M418 362h0M432 362h0M447 362h0M461 362h0M476 362h0M490 362h0M367 376h0M382 376h0M396 376h0M411 376h0M425 376h0M440 376h0M454 376h0M360 389h0M374 389h0M389 389h0",
    "M650 254h0M664 254h0M643 267h0M657 267h0M672 267h0M686 267h0M621 281h0M636 281h0M650 281h0M664 281h0M679 281h0M121 294h0M614 294h0M628 294h0M643 294h0M657 294h0M672 294h0M592 308h0M606 308h0M621 308h0M636 308h0M650 308h0M664 308h0M150 322h0M570 322h0M585 322h0M599 322h0M614 322h0M628 322h0M643 322h0M657 322h0M157 335h0M171 335h0M563 335h0M577 335h0M592 335h0M606 335h0M621 335h0M636 335h0M179 349h0M193 349h0M541 349h0M556 349h0M570 349h0M585 349h0M599 349h0M614 349h0M628 349h0M505 362h0M519 362h0M534 362h0M548 362h0M563 362h0M577 362h0M592 362h0M606 362h0M469 376h0M483 376h0M498 376h0M512 376h0M527 376h0M541 376h0M556 376h0M570 376h0M585 376h0M599 376h0M403 389h0M418 389h0M432 389h0M447 389h0M461 389h0M476 389h0M490 389h0M505 389h0M519 389h0M534 389h0M548 389h0M563 389h0M577 389h0M367 403h0M382 403h0M396 403h0M411 403h0M425 403h0M440 403h0M454 403h0M469 403h0M483 403h0M498 403h0M512 403h0M527 403h0M541 403h0M556 403h0M360 417h0M374 417h0M389 417h0M403 417h0M418 417h0M432 417h0M447 417h0M461 417h0M476 417h0M490 417h0M505 417h0M519 417h0M367 430h0M382 430h0M396 430h0M411 430h0M425 430h0M440 430h0M454 430h0M469 430h0M483 430h0M374 444h0M389 444h0M403 444h0M418 444h0M432 444h0M447 444h0",
    "M766 281h0M686 294h0M701 294h0M715 294h0M730 294h0M744 294h0M759 294h0M679 308h0M694 308h0M708 308h0M723 308h0M737 308h0M672 322h0M686 322h0M701 322h0M715 322h0M730 322h0M650 335h0M664 335h0M679 335h0M694 335h0M708 335h0M723 335h0M643 349h0M657 349h0M672 349h0M686 349h0M701 349h0M715 349h0M621 362h0M636 362h0M650 362h0M664 362h0M679 362h0M694 362h0M614 376h0M628 376h0M643 376h0M657 376h0M672 376h0M686 376h0M592 389h0M606 389h0M621 389h0M636 389h0M650 389h0M664 389h0M679 389h0M570 403h0M585 403h0M599 403h0M614 403h0M628 403h0M643 403h0M657 403h0M534 417h0M548 417h0M563 417h0M577 417h0M592 417h0M606 417h0M621 417h0M636 417h0M498 430h0M512 430h0M527 430h0M541 430h0M556 430h0M570 430h0M585 430h0M599 430h0M614 430h0M628 430h0M461 444h0M476 444h0M490 444h0M505 444h0M519 444h0M534 444h0M548 444h0M563 444h0M577 444h0M592 444h0M606 444h0M396 457h0M411 457h0M425 457h0M440 457h0M454 457h0M469 457h0M483 457h0M498 457h0M512 457h0M527 457h0M541 457h0M556 457h0M570 457h0M585 457h0M389 471h0M403 471h0M418 471h0M432 471h0M447 471h0M461 471h0M476 471h0M490 471h0M505 471h0M519 471h0M534 471h0M548 471h0M396 484h0M411 484h0M425 484h0M440 484h0M454 484h0M469 484h0M483 484h0M498 484h0M512 484h0M527 484h0M403 498h0M418 498h0M432 498h0M447 498h0M461 498h0M476 498h0M411 512h0",
    "M752 308h0M744 322h0M737 335h0M730 349h0M708 362h0M723 362h0M701 376h0M715 376h0M694 389h0M672 403h0M686 403h0M650 417h0M664 417h0M643 430h0M657 430h0M621 444h0M636 444h0M650 444h0M599 457h0M614 457h0M628 457h0M643 457h0M563 471h0M577 471h0M592 471h0M606 471h0M621 471h0M636 471h0M650 471h0M541 484h0M556 484h0M570 484h0M585 484h0M599 484h0M614 484h0M628 484h0M643 484h0M490 498h0M505 498h0M519 498h0M534 498h0M548 498h0M563 498h0M577 498h0M592 498h0M606 498h0M621 498h0M636 498h0M425 512h0M440 512h0M454 512h0M469 512h0M483 512h0M498 512h0M512 512h0M527 512h0M541 512h0M556 512h0M570 512h0M585 512h0M599 512h0M614 512h0M403 525h0M418 525h0M432 525h0M447 525h0M461 525h0M476 525h0M490 525h0M505 525h0M519 525h0M534 525h0M548 525h0M563 525h0M577 525h0M396 539h0M411 539h0M425 539h0M440 539h0M454 539h0M469 539h0M483 539h0M498 539h0M512 539h0M527 539h0M541 539h0M556 539h0M389 552h0M403 552h0M418 552h0M432 552h0M447 552h0M461 552h0M476 552h0M490 552h0M505 552h0M519 552h0M382 566h0M396 566h0M411 566h0M425 566h0M440 566h0M454 566h0M469 566h0",
    "M650 498h0M628 512h0M643 512h0M657 512h0M592 525h0M606 525h0M621 525h0M636 525h0M650 525h0M664 525h0M570 539h0M585 539h0M599 539h0M614 539h0M628 539h0M643 539h0M657 539h0M534 552h0M548 552h0M563 552h0M577 552h0M592 552h0M606 552h0M621 552h0M636 552h0M650 552h0M664 552h0M483 566h0M498 566h0M512 566h0M527 566h0M541 566h0M556 566h0M570 566h0M585 566h0M599 566h0M614 566h0M628 566h0M643 566h0M389 579h0M403 579h0M418 579h0M432 579h0M447 579h0M461 579h0M476 579h0M490 579h0M505 579h0M519 579h0M534 579h0M548 579h0M563 579h0M577 579h0M592 579h0M606 579h0M382 593h0M396 593h0M411 593h0M425 593h0M440 593h0M454 593h0M469 593h0M483 593h0M498 593h0M512 593h0M527 593h0M541 593h0M556 593h0M570 593h0M585 593h0M403 607h0M418 607h0M432 607h0M447 607h0M461 607h0M476 607h0M490 607h0M505 607h0M519 607h0M534 607h0M548 607h0M396 620h0M411 620h0M425 620h0M440 620h0M454 620h0M469 620h0M483 620h0M498 620h0M418 634h0M432 634h0",
    "M759 539h0M752 552h0M657 566h0M730 566h0M744 566h0M621 579h0M636 579h0M708 579h0M723 579h0M737 579h0M599 593h0M614 593h0M715 593h0M563 607h0M577 607h0M592 607h0M606 607h0M512 620h0M527 620h0M541 620h0M556 620h0M570 620h0M585 620h0M599 620h0M447 634h0M461 634h0M476 634h0M490 634h0M505 634h0M519 634h0M534 634h0M548 634h0M563 634h0M577 634h0M592 634h0M606 634h0M411 647h0M425 647h0M440 647h0M454 647h0M469 647h0M483 647h0M498 647h0M512 647h0M527 647h0M541 647h0M556 647h0M570 647h0M585 647h0M599 647h0M418 661h0M432 661h0M447 661h0M461 661h0M476 661h0M490 661h0M505 661h0M519 661h0M534 661h0M548 661h0M563 661h0M577 661h0M411 674h0M425 674h0M440 674h0M454 674h0M469 674h0M483 674h0M498 674h0M512 674h0M527 674h0M541 674h0M418 688h0M432 688h0M447 688h0M461 688h0M476 688h0M490 688h0",
    "M752 579h0M730 593h0M744 593h0M708 607h0M723 607h0M737 607h0M701 620h0M715 620h0M730 620h0M694 634h0M708 634h0M723 634h0M737 634h0M701 647h0M715 647h0M730 647h0M592 661h0M708 661h0M723 661h0M556 674h0M570 674h0M585 674h0M505 688h0M519 688h0M534 688h0M548 688h0M563 688h0M577 688h0M440 702h0M454 702h0M469 702h0M483 702h0M498 702h0M512 702h0M527 702h0M541 702h0M556 702h0M570 702h0M447 715h0M461 715h0M476 715h0M490 715h0M505 715h0M519 715h0M534 715h0M548 715h0M563 715h0M454 729h0M469 729h0M483 729h0M498 729h0M512 729h0M527 729h0M541 729h0M556 729h0M447 742h0M461 742h0M476 742h0M490 742h0M505 742h0M519 742h0M534 742h0M454 756h0M469 756h0",
)
_POINTS = {
    "AGO": (440, 527),
    "BDI": (559, 435),
    "BEN": (284, 293),
    "BFA": (246, 269),
    "BWA": (502, 630),
    "CAF": (469, 328),
    "CIV": (204, 322),
    "CMR": (385, 353),
    "COD": (495, 420),
    "COG": (419, 399),
    "COM": (693, 522),
    "CPV": (24, 244),
    "DJI": (685, 276),
    "DZA": (288, 115),
    "EGY": (554, 128),
    "ERI": (643, 236),
    "ETH": (651, 317),
    "GAB": (378, 405),
    "GHA": (250, 320),
    "GIN": (160, 290),
    "GMB": (110, 259),
    "GNB": (115, 274),
    "GNQ": (350, 376),
    "KEN": (639, 395),
    "LBR": (165, 333),
    "LBY": (440, 123),
    "LSO": (542, 707),
    "MAR": (188, 71),
    "MDG": (727, 594),
    "MLI": (240, 206),
    "MOZ": (638, 545),
    "MRT": (163, 197),
    "MUS": (836, 612),
    "MWI": (596, 540),
    "NAM": (431, 614),
    "NER": (355, 219),
    "NGA": (335, 302),
    "RWA": (561, 420),
    "SDN": (553, 231),
    "SEN": (112, 243),
    "SLE": (142, 311),
    "SOM": (712, 363),
    "SSD": (564, 325),
    "STP": (330, 390),
    "SWZ": (575, 676),
    "SYC": (815, 449),
    "TCD": (446, 243),
    "TGO": (271, 309),
    "TUN": (350, 50),
    "TZA": (610, 463),
    "UGA": (589, 380),
    "ZAF": (497, 709),
    "ZMB": (524, 553),
    "ZWE": (559, 597),
}


def _logo(path):
    if path is None or not pathlib.Path(path).exists():
        return ""
    data = base64.b64encode(pathlib.Path(path).read_bytes()).decode()
    return f'<div class="wl-logo"><img alt="AfricInvest" src="data:image/png;base64,{data}"></div>'


def build(iso_codes, logo_path=LOGO):
    """The overlay as one HTML string. Markets without a position are skipped."""
    far = max(math.hypot(x - _TUNIS[0], y - _TUNIS[1]) for x, y in _POINTS.values())
    rings = "".join(f'<path class="wl-ring" style="animation-delay:{.15 + i * .09:.2f}s" d="{d}"/>'
                    for i, d in enumerate(_RINGS))
    arcs, nodes = [], []
    shown = [c for c in iso_codes if c in _POINTS]
    for i, code in enumerate(sorted(shown, key=lambda c: math.dist(_TUNIS, _POINTS[c]))):
        x, y = _POINTS[code]
        d = math.dist(_TUNIS, (x, y))
        at = .9 + 1.7 * d / far
        colour = _LIGHT[i % len(_LIGHT)]
        mx, my = (x + _TUNIS[0]) / 2 + (y - _TUNIS[1]) * .16, (y + _TUNIS[1]) / 2 - (x - _TUNIS[0]) * .16
        if d > 5:
            arcs.append(f'<path class="wl-arc" pathLength="1" stroke="{colour}" '
                        f'style="animation-delay:{at - .55:.2f}s" d="M{_TUNIS[0]} {_TUNIS[1]}Q{mx:.0f} {my:.0f} {x} {y}"/>')
        nodes.append(f'<circle class="wl-halo" cx="{x}" cy="{y}" r="6" stroke="{colour}" style="animation-delay:{at:.2f}s"/>'
                     f'<circle class="wl-node" cx="{x}" cy="{y}" r="5" fill="{colour}" style="animation-delay:{at:.2f}s"/>')
    words = "".join(f'<span style="animation-delay:{.75 + i * .16:.2f}s">{html.escape(w)}&nbsp;</span>'
                    for i, w in enumerate(TITLE.split()))
    # An image, not inline SVG: Streamlit strips <svg> from page HTML, and an SVG
    # used as an image still plays its own animation.
    picture = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 -20 900 800">'
               f"<style>{_MAP_CSS}</style>{rings}{''.join(arcs)}{''.join(nodes)}</svg>")
    return f"""<div class="wl" role="dialog" aria-label="Welcome">
<style>{_CSS}</style>
<label class="wl-skip"><input type="checkbox" class="wl-x">Skip</label>
<div class="wl-page"><div class="wl-in">
<div class="wl-text">{_logo(logo_path)}
<div class="wl-hello">Welcome to the</div>
<div class="wl-title">{words}</div>
<div class="wl-by"><div><small>By</small><b>{html.escape(OWNER)}</b><i>{html.escape(OWNER_ROLE)}</i></div>
<div><small>Developed by</small><b>{html.escape(DEVELOPER)}</b></div></div>
<div class="wl-bars"><span></span><span></span><span></span></div></div>
<img class="wl-map" alt="" src="data:image/svg+xml;base64,{base64.b64encode(picture.encode()).decode()}">
</div></div>
<div class="wl-sweep"><span></span><span></span><span></span></div></div>"""


_MAP_CSS = f"""
.wl-ring{{stroke:#6F93D6;stroke-width:5.4;stroke-linecap:round;fill:none;opacity:0;animation:wl-ring .9s ease-out forwards}}
.wl-arc{{fill:none;stroke-width:1.3;stroke-dasharray:1;stroke-dashoffset:1;opacity:.6;animation:wl-draw .8s ease-out forwards,wl-fade .9s ease-in 3.2s forwards}}
.wl-node{{transform-box:fill-box;transform-origin:center;transform:scale(0);animation:wl-pop .5s cubic-bezier(.3,1.8,.5,1) forwards}}
.wl-halo{{fill:none;stroke-width:1.6;transform-box:fill-box;transform-origin:center;opacity:0;animation:wl-halo 1.3s ease-out 2}}
@keyframes wl-ring{{0%{{opacity:0}}45%{{opacity:1}}100%{{opacity:.42}}}}
@keyframes wl-draw{{to{{stroke-dashoffset:0}}}}
@keyframes wl-pop{{to{{transform:scale(1)}}}}
@keyframes wl-halo{{0%{{opacity:.9;transform:scale(1)}}100%{{opacity:0;transform:scale(5)}}}}
@keyframes wl-fade{{to{{opacity:0}}}}
@media (prefers-reduced-motion:reduce){{.wl-halo,.wl-arc{{display:none}}.wl-ring,.wl-node{{animation-duration:.01s;animation-delay:0s}}}}
"""

# The bars and the edge of the navy page travel the same distance with the same
# timing, so the edge always sits behind the bars and never shows a gap.
_CSS = f"""
.wl{{position:fixed;inset:0;z-index:2147483000;overflow:hidden;animation:wl-gone .01s linear {HOLD_SECONDS + EXIT_SECONDS:.2f}s forwards;font-family:"Segoe UI",Calibri,Arial,sans-serif}}
.wl-page{{position:absolute;inset:0;background:radial-gradient(1200px 800px at 72% 45%,#0A3A8C 0%,{NAVY} 55%,#001338 100%);color:#fff;clip-path:polygon(0 0,146% 0,138% 100%,0 100%);animation:wl-wipe {EXIT_SECONDS}s cubic-bezier(.65,0,.3,1) {HOLD_SECONDS:.2f}s forwards}}
.wl-in{{height:100%;display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);align-items:center;gap:2vw;padding:4vh 4vw 4vh 6vw;box-sizing:border-box}}
.wl-logo{{opacity:0;animation:wl-up .7s ease-out .1s forwards}}
.wl-logo img{{width:clamp(210px,20vw,360px);height:auto;display:block}}
.wl-hello{{margin-top:4vh;font-size:clamp(18px,1.9vw,32px);color:#C9D7F2;opacity:0;animation:wl-up .7s ease-out .45s forwards}}
.wl-title{{font-size:clamp(34px,4.5vw,78px);line-height:1.08;font-weight:700;letter-spacing:-.01em;margin:.6vh 0 3.4vh}}
.wl-title span{{display:inline-block;opacity:0;transform:translateY(.5em) rotate(3deg);filter:blur(8px);animation:wl-word .75s cubic-bezier(.2,.8,.2,1) forwards}}
.wl-by{{display:flex;gap:4vw;opacity:0;animation:wl-up .8s ease-out 1.9s forwards}}
.wl-by small,.wl-by i{{display:block;font-style:normal;font-size:clamp(13px,1vw,17px);color:#C9D7F2}}
.wl-by b{{display:block;font-size:clamp(18px,1.6vw,27px);font-weight:600;line-height:1.35}}
.wl-bars{{display:flex;gap:8px;margin-top:5vh;width:min(420px,80%)}}
.wl-bars span{{flex:1;height:6px;border-radius:3px;background:rgba(255,255,255,.16);position:relative;overflow:hidden}}
.wl-bars span::after{{content:"";position:absolute;inset:0;border-radius:3px;transform:scaleX(0);transform-origin:left;animation:wl-fill {(HOLD_SECONDS - .4) / 3:.2f}s linear forwards}}
.wl-bars span:nth-child(1)::after{{background:#C2395B;animation-delay:.3s}}
.wl-bars span:nth-child(2)::after{{background:#1E9E78;animation-delay:{.3 + (HOLD_SECONDS - .4) / 3:.2f}s}}
.wl-bars span:nth-child(3)::after{{background:{ORANGE};animation-delay:{.3 + 2 * (HOLD_SECONDS - .4) / 3:.2f}s}}
.wl-map{{width:100%;height:86vh;object-fit:contain;animation:wl-drift {HOLD_SECONDS + 1:.1f}s ease-out both;transform-origin:45% 50%}}
.wl-sweep{{position:absolute;top:0;left:0;height:100%;width:60vw;display:flex;gap:1.1vw;transform:translateX(112vw) skewX(-8deg);animation:wl-sweep {EXIT_SECONDS}s cubic-bezier(.65,0,.3,1) {HOLD_SECONDS:.2f}s forwards}}
.wl-sweep span{{flex:1.2;background:{BURGUNDY}}}.wl-sweep span:nth-child(2){{flex:1.6;background:{GREEN}}}.wl-sweep span:nth-child(3){{flex:.8;background:{ORANGE}}}
.wl-skip{{position:absolute;right:28px;bottom:24px;z-index:2;color:#fff;font-size:15px;padding:8px 18px;border:1px solid rgba(255,255,255,.5);border-radius:20px;cursor:pointer;animation:wl-fade .2s linear {HOLD_SECONDS - .2:.2f}s forwards}}
.wl-skip:hover{{background:rgba(255,255,255,.14)}}
.wl-x{{position:absolute;opacity:0}}
.wl-skip:focus-within{{outline:3px solid {ORANGE};outline-offset:2px}}
.wl:has(.wl-x:checked){{opacity:0;visibility:hidden;transition:opacity .35s,visibility 0s .35s}}
@keyframes wl-gone{{0%,100%{{visibility:hidden}}}}
@keyframes wl-up{{from{{opacity:0;transform:translateY(16px)}}to{{opacity:1;transform:none}}}}
@keyframes wl-word{{to{{opacity:1;transform:none;filter:none}}}}
@keyframes wl-fill{{to{{transform:scaleX(1)}}}}
@keyframes wl-fade{{to{{opacity:0}}}}
@keyframes wl-sweep{{to{{transform:translateX(-72vw) skewX(-8deg)}}}}
@keyframes wl-wipe{{to{{clip-path:polygon(0 0,-38% 0,-46% 100%,0 100%)}}}}
@keyframes wl-drift{{from{{transform:scale(.94)}}to{{transform:scale(1.02)}}}}
@media (max-width:800px){{.wl-in{{grid-template-columns:1fr}}.wl-map{{position:absolute;inset:0;height:100%;opacity:.35;z-index:-1}}}}
@media (prefers-reduced-motion:reduce){{.wl *{{animation-duration:.01s!important;animation-delay:0s!important}}.wl-sweep{{display:none}}.wl-page{{animation:wl-gone .01s linear {HOLD_SECONDS:.2f}s forwards!important}}.wl-skip{{animation:none!important}}}}
"""


def show(st, iso_codes):
    """Draw the welcome once per browser tab.

    The placeholder is created on EVERY run so the elements after it keep their
    position; the same overlay is sent again only while it is still playing, so
    a rerun in those seconds neither cuts it short nor starts it over.
    """
    slot = st.empty()
    started = st.session_state.setdefault("_welcome_started", time.time())
    if time.time() - started < HOLD_SECONDS + EXIT_SECONDS:
        slot.html(build(list(iso_codes)))
