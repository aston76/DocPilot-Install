<?php
declare(strict_types=1);
require __DIR__.'/version.php';

function check_case($label,$ok): void {
    if (!$ok) throw new RuntimeException($label);
    echo $label, PHP_EOL;
}

$tag = 'v1.2.3-beta.9';
$older = 'v1.2.3-beta.8';
$feed = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><link rel="alternate" href="'.RELEASE_ROOT.'/releases/tag/'.$tag.'"/></entry></feed>';
$assets = [];
foreach ([ZIP_NAME, ZIP_NAME.'.sha256'] as $name) $assets[]=['name'=>$name,'state'=>'uploaded','size'=>20];
$api = json_encode([
    ['draft'=>false,'tag_name'=>$tag,'assets'=>[$assets[0]]],
    ['draft'=>false,'tag_name'=>$older,'assets'=>$assets],
    ['draft'=>true,'tag_name'=>'v2.0.0','assets'=>$assets],
]);
$mock = function ($url) use ($tag,$feed,$api) {
    if ($url === RELEASE_API) return [200,$api,''];
    if ($url === RELEASE_ROOT.'/releases.atom') return [200,$feed,'new-etag'];
    if ($url === RELEASE_ROOT.'/releases/expanded_assets/'.$tag) return [200,'<a href="/aston76/DocPilot-Install/releases/download/'.$tag.'/'.ZIP_NAME.'">',''];
    throw new RuntimeException('Unexpected endpoint');
};
check_case('incomplete new beta fallback selects prior complete release',github_version([],$mock) === [$older,'']);
$complete = function ($url) use ($mock,$tag) {
    if ($url === RELEASE_ROOT.'/releases/expanded_assets/'.$tag) {
        $rel='/aston76/DocPilot-Install/releases/download/'.$tag.'/';
        return [200,'<a href="'.$rel.ZIP_NAME.'"></a><a href="'.$rel.ZIP_NAME.'.sha256">',''];
    }
    return $mock($url);
};
check_case('new complete tagged beta promoted',github_version([],$complete) === [$tag,'new-etag']);
check_case('unchanged ETag conserves last verified release',github_version(['version'=>$tag,'etag'=>'abc'],static function($url,$etag){return [$etag==='abc'?304:500,'',''];})===[$tag,'abc']);
check_case('semantic release ordering',highest(['v3.0.0-beta.9','v3.0.0','v3.0.0-beta.10','invalid'])===['v3.0.0','v3.0.0-beta.10','v3.0.0-beta.9']);
