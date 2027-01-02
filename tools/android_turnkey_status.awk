# Turnkey can exit successfully even when Android SDK validation fails.
/(^|[[:space:]])Android:[[:space:]]*\(Status=/ {
    found++
    if ($0 !~ /Android:[[:space:]]*\(Status=Valid[,)]/) invalid++
    if (report && found <= 5 && match($0, /Android:[[:space:]]*\(Status=[A-Za-z0-9_]+/)) {
        status = substr($0, RSTART, RLENGTH)
        sub(/^.*Status=/, "", status)
        print "Android Turnkey status=" status
    }
}
END {exit (!found || invalid)}
