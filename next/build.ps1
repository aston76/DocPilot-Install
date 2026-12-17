$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $exe='base48/DocPilot.exe'
    $js='base48/web/assets/index-CEFd-v_U.support-beta48.js'
    if((Get-FileHash $exe).Hash -ne 'f094a80d142bfa9d08bf70cc3507eedbb7620c1279ed7be5b13c053c481ebfda' -or
       (Get-FileHash $js).Hash -ne '51c612af6c30b7a9cceeca8145143a0edd1bd8807f1608f258eb779be6ad2cd5'){throw 'Base bêta 48 différente'}
    foreach($n in 'roles49/build','doublons/build','simple/buildref','simple/build','ameliorations/build','ameliorations/ia/build','ameliorations/langues/build','ameliorations/confiance/build','ameliorations/horaires/build','ameliorations/interface/build','ameliorations/horaires/interface','ameliorations/recherche/build'){
        & python -B -X utf8 "$n.py"
        if($LASTEXITCODE){throw $n}
    }
    if((Get-FileHash 'ameliorations/horaires/DocPilot.exe').Hash -ne '33d7f9991cce5adb1522b049bb3007f6a5a7e24d9bd44c8e5b6962d4102c345d'){throw 'Exécutable différent'}
    if((Get-FileHash 'ameliorations/recherche/interface.mjs').Hash -ne '4393f5c0b682694f2352ebdddc2ab2737426075d7a53ccf16c5fa1deedf8718e'){throw 'Interface différente'}
} finally {Pop-Location}
