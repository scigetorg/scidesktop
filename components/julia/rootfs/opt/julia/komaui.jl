using KomaMRI
using KomaMRI: Bonito

function _constant_time_equal(a::AbstractString, b::AbstractString)
    ab = codeunits(a)
    bb = codeunits(b)
    length(ab) == length(bb) || return false
    diff = UInt8(0)
    @inbounds for i in eachindex(ab, bb)
        diff |= ab[i] ⊻ bb[i]
    end
    return diff == UInt8(0)
end

# Bonito calls the handler for HTTP requests and before WebSocket upgrades.
function scidesktop_komaui(port, prefix, token)
    isempty(token) && error("KomaUI requires a session token")
    function session_handler(context)
        http = Bonito.HTTPServer.HTTP
        _constant_time_equal(http.header(context.request, "X-KomaUI-Token", ""), token) || return http.Response(403)
        return Bonito.HTTPServer.delegate(context)
    end

    window = KomaUI(; return_window=true, show_window=false)
    window.server[] = Bonito.Server(window.app, "127.0.0.1", port;
                                    handler=session_handler, proxy_url=prefix)
    return window
end
