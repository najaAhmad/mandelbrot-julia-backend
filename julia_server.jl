using ZMQ
using JSON
using Symbolics
using Roots    # only needed for equation solver; if you keep the equation part

# -------------------------------------------------------------------
# Equation solver (unchanged, except we keep it as before)
# -------------------------------------------------------------------
function solve_equation(expr_str, var_str)
    # ... (keep your previous implementation) ...
    # The working version from the previous step goes here.
    # For brevity, I'll include a minimal version that uses Roots.
    # But if you want to keep the regex parser, replace accordingly.
    try
        if occursin("=", expr_str)
            lhs, rhs = split(expr_str, "=")
            expr_str = "$lhs - ($rhs)"
        end
        f_expr = Meta.parse(expr_str)
        f(x) = eval(f_expr)
        roots = find_zeros(f, -1000, 1000)
        return Dict("roots" => roots)
    catch e
        return Dict("error" => string(e))
    end
end

# -------------------------------------------------------------------
# Mandelbrot computation
# -------------------------------------------------------------------
function mandelbrot(width, height, center_x, center_y, zoom, max_iter=256)
    # Compute bounds
    x_range = zoom
    y_range = zoom * height / width
    x_min = center_x - x_range / 2
    x_max = center_x + x_range / 2
    y_min = center_y - y_range / 2
    y_max = center_y + y_range / 2

    # Allocate image: (width, height, 3) for RGB, row‑major order
    img = zeros(UInt8, width, height, 3)

    for y in 1:height
        for x in 1:width
            # Map pixel to complex coordinate
            c_real = x_min + (x-1) * (x_max - x_min) / (width-1)
            c_imag = y_min + (y-1) * (y_max - y_min) / (height-1)
            c = Complex(c_real, c_imag)
            z = Complex(0.0, 0.0)
            iter = 0
            while iter < max_iter && abs(z) <= 2.0
                z = z*z + c
                iter += 1
            end
            # Color based on iteration count
            if iter == max_iter
                r, g, b = 0, 0, 0
            else
                # Smooth coloring (HSV-like)
                hue = (iter % 256) / 256.0
                r = UInt8(floor(255 * (0.5 + 0.5*sin(2π*hue))))
                g = UInt8(floor(255 * (0.5 + 0.5*sin(2π*hue + 2π/3))))
                b = UInt8(floor(255 * (0.5 + 0.5*sin(2π*hue + 4π/3))))
            end
            img[x, y, 1] = r
            img[x, y, 2] = g
            img[x, y, 3] = b
        end
    end
    # Return flat bytes (row‑major order: x changes fastest)
    return vec(img)
end

# -------------------------------------------------------------------
# Main server loop
# -------------------------------------------------------------------
function main()
    ctx = ZMQ.Context()
    sock = ZMQ.Socket(ctx, ZMQ.REP)
    ZMQ.bind(sock, "tcp://*:5555")
    println("Julia server listening on tcp://*:5555")

    while true
        msg = ZMQ.recv(sock)
        data = JSON.parse(String(msg))
        command = get(data, "command", "equation")

        if command == "equation"
            equation = data["equation"]
            variable = get(data, "variable", "x")
            result = solve_equation(equation, variable)
            ZMQ.send(sock, JSON.json(result))

        elseif command == "mandelbrot"
            center = data["center"]          # [x, y]
            zoom = data["zoom"]
            width = data["width"]
            height = data["height"]
            max_iter = get(data, "max_iter", 256)

            img_bytes = mandelbrot(width, height, center[1], center[2], zoom, max_iter)

            # Send multipart: first part metadata (JSON), second part raw bytes
            meta = Dict("command" => "mandelbrot_result",
                        "width"  => width,
                        "height" => height)
            ZMQ.send(sock, JSON.json(meta), ZMQ.SNDMORE)
            ZMQ.send(sock, img_bytes)

        else
            ZMQ.send(sock, JSON.json(Dict("error" => "Unknown command")))
        end
    end
end

main()
