[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ErrorActionPreference = "SilentlyContinue"

$Root = Split-Path -Parent $PSScriptRoot
$Config = Get-Content (Join-Path $Root "config.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$StagingDir = Join-Path $Root "staging"
if (-not (Test-Path $StagingDir)) { New-Item -ItemType Directory -Path $StagingDir | Out-Null }

$RedditHeaders = @{ "User-Agent" = "windows:morgenblatt.digest:v1.0"; "Accept" = "application/json" }
$WebHeaders    = @{ "User-Agent" = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Morgenblatt/1.0" }
$Items = New-Object System.Collections.ArrayList

function Get-XmlText($Node) {
    if ($null -eq $Node) { return "" }
    if ($Node -is [string]) { return $Node }
    if ($Node.InnerText) { return [string]$Node.InnerText }
    if ($Node.'#cdata-section') { return [string]$Node.'#cdata-section' }
    if ($Node.'#text') { return [string]$Node.'#text' }
    return [string]$Node
}

function Clean-Text([string]$Text) {
    if ([string]::IsNullOrWhiteSpace($Text)) { return "" }
    $t = [System.Net.WebUtility]::HtmlDecode($Text)
    $t = [regex]::Replace($t, "<[^>]+>", " ")
    $t = [regex]::Replace($t, "\s+", " ").Trim()
    if ($t.Length -gt 450) { return $t.Substring(0, 450) + "..." }
    return $t
}

function Extract-FirstImg([string]$Html) {
    if ([string]::IsNullOrWhiteSpace($Html)) { return $null }
    $decoded = [System.Net.WebUtility]::HtmlDecode($Html)
    $m = [regex]::Match($decoded, '<img[^>]+src="([^"]+)"', [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
    if ($m.Success) { return $m.Groups[1].Value }
    return $null
}

# 1. Reddit über old.reddit.com JSON (inkl. Einzelbilder & Galerien)
foreach ($sub in $Config.sources.reddit) {
    try {
        $url = "https://old.reddit.com/r/$($sub.subreddit)/top.json?t=day&limit=$($sub.limit)&raw_json=1"
        $res = Invoke-RestMethod -Uri $url -Headers $RedditHeaders -TimeoutSec 12
        foreach ($child in $res.data.children) {
            $p = $child.data
            if ($p.stickied) { continue }
            $img = $null
            if ($p.url_overridden_by_dest -match "\.(jpg|jpeg|png|webp)(\?.*)?$") {
                $img = $p.url_overridden_by_dest
            } elseif ($p.preview -and $p.preview.images -and $p.preview.images.Count -gt 0) {
                $img = $p.preview.images[0].source.url
            } elseif ($p.media_metadata) {
                $firstKey = ($p.media_metadata.PSObject.Properties | Select-Object -First 1).Name
                if ($firstKey -and $p.media_metadata.$firstKey.s.u) {
                    $img = $p.media_metadata.$firstKey.s.u
                }
            }
            [void]$Items.Add([ordered]@{
                source    = "Reddit r/$($sub.subreddit)"
                section   = $sub.section
                title     = Clean-Text $p.title
                summary   = Clean-Text $p.selftext
                url       = "https://www.reddit.com$($p.permalink)"
                link_url  = $p.url_overridden_by_dest
                image_url = $img
                score     = $p.score
                comments  = $p.num_comments
            })
        }
        Start-Sleep -Milliseconds 350
    } catch { }
}

# 2. GitHub (Aktuelle stark wachsende Repos + OpenGraph-Bild)
try {
    $since = (Get-Date).AddDays(-[int]$Config.sources.github_trending_days).ToString("yyyy-MM-dd")
    $ghUrl = "https://api.github.com/search/repositories?q=created:>$since&sort=stars&order=desc&per_page=$($Config.sources.github_limit)"
    $gh = Invoke-RestMethod -Uri $ghUrl -Headers $WebHeaders -TimeoutSec 12
    foreach ($repo in $gh.items) {
        [void]$Items.Add([ordered]@{
            source    = "GitHub"
            section   = "tech"
            title     = "$($repo.full_name) ($($repo.stargazers_count) Stars)"
            summary   = Clean-Text $repo.description
            url       = $repo.html_url
            image_url = "https://opengraph.githubassets.com/1/$($repo.full_name)"
            language  = $repo.language
            score     = $repo.stargazers_count
        })
    }
} catch { }

# 3. Hacker News (Top Stories)
try {
    $hnIds = Invoke-RestMethod -Uri "https://hacker-news.firebaseio.com/v0/topstories.json" -TimeoutSec 10
    $limit = [Math]::Min([int]$Config.sources.hackernews_limit, $hnIds.Count)
    for ($i = 0; $i -lt $limit; $i++) {
        $st = Invoke-RestMethod -Uri "https://hacker-news.firebaseio.com/v0/item/$($hnIds[$i]).json" -TimeoutSec 6
        if ($st -and $st.title) {
            [void]$Items.Add([ordered]@{
                source    = "Hacker News"
                section   = "tech"
                title     = Clean-Text $st.title
                summary   = ""
                url       = if ($st.url) { $st.url } else { "https://news.ycombinator.com/item?id=$($st.id)" }
                hn_url    = "https://news.ycombinator.com/item?id=$($st.id)"
                image_url = $null
                score     = $st.score
                comments  = $st.descendants
            })
        }
    }
} catch { }

# 4. RSS / Atom / RDF (inkl. sauberer CDATA-Auslesung für Heise, OÖN, Handelsblatt, ORF)
foreach ($feed in $Config.sources.rss) {
    try {
        $resp = Invoke-WebRequest -Uri $feed.url -Headers $WebHeaders -TimeoutSec 12 -UseBasicParsing
        [xml]$xml = $resp.Content
        if ($xml.rss -and $xml.rss.channel.item) {
            $entries = @($xml.rss.channel.item) | Select-Object -First $feed.limit
            foreach ($e in $entries) {
                $img = $null
                if ($e.enclosure -and $e.enclosure.url) { $img = $e.enclosure.url }
                elseif ($e.content -and $e.content.url) { $img = $e.content.url }
                elseif ($e.thumbnail -and $e.thumbnail.url) { $img = $e.thumbnail.url }
                else { $img = Extract-FirstImg (Get-XmlText $e.description) }
                [void]$Items.Add([ordered]@{
                    source    = $feed.name
                    section   = $feed.section
                    title     = Clean-Text (Get-XmlText $e.title)
                    summary   = Clean-Text (Get-XmlText $e.description)
                    url       = (Get-XmlText $e.link)
                    image_url = $img
                    pub_date  = (Get-XmlText $e.pubDate)
                })
            }
        } elseif ($xml.RDF -and $xml.RDF.item) {
            $entries = @($xml.RDF.item) | Select-Object -First $feed.limit
            foreach ($e in $entries) {
                [void]$Items.Add([ordered]@{
                    source    = $feed.name
                    section   = $feed.section
                    title     = Clean-Text (Get-XmlText $e.title)
                    summary   = Clean-Text (Get-XmlText $e.description)
                    url       = (Get-XmlText $e.link)
                    image_url = $null
                    pub_date  = (Get-XmlText $e.date)
                })
            }
        } elseif ($xml.feed -and $xml.feed.entry) {
            $entries = @($xml.feed.entry) | Select-Object -First $feed.limit
            foreach ($e in $entries) {
                $link = ""
                if ($e.link -is [System.Array]) { $link = ($e.link | Select-Object -First 1).href }
                elseif ($e.link.href) { $link = $e.link.href }
                else { $link = Get-XmlText $e.link }
                $rawSum = if ($e.summary) { Get-XmlText $e.summary } else { Get-XmlText $e.content }
                [void]$Items.Add([ordered]@{
                    source    = $feed.name
                    section   = $feed.section
                    title     = Clean-Text (Get-XmlText $e.title)
                    summary   = Clean-Text $rawSum
                    url       = $link
                    image_url = Extract-FirstImg $rawSum
                    pub_date  = (Get-XmlText $e.updated)
                })
            }
        }
    } catch { }
}

$Out = [ordered]@{
    fetched_at  = (Get-Date).ToString("o")
    total_items = $Items.Count
    items       = $Items
}

$OutPath = Join-Path $StagingDir "latest_raw.json"
$Out | ConvertTo-Json -Depth 6 | Set-Content -Path $OutPath -Encoding UTF8
Write-Output "Fetched $($Items.Count) items -> $OutPath"
