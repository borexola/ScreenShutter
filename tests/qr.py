"""QR codes for the tests, one number per row, and a picture made of them. The addresses in them do not exist."""
from PIL import Image

ADDRESS = "https://ferry.example/tickets?boat=14-20&seat=7"
WIFI = "WIFI:T:WPA;S:Harbour guest;P:not-a-real-one;;"
TRICK = "https://bank.example@other.example/login"
ROWS = {
        ADDRESS: ("1fdba537f", "104fd6441", "17405de5d", "17593855d", "17521ae5d", "105b29c41", "1fd55557f",
        "1b4fe00", "117539cf9", "162d78a8c", "17d8f4a0a", "43ea1842", "ce5909fb", "c82c760c", "18dbadbda",
        "1e2ef8bc8", "3c21bc5a", "aa8f468e", "1b5f2822a", "1e162c823", "1776871d8", "1892daa8a", "6e1dafb2",
        "28fcfc5b", "1e6b68df8", "1ebcb16", "1fdaa515a", "104c11511", "1751305fb", "174747376", "1745e1c70",
        "104f7c988", "1fd38bf89"),
        WIFI: ("1fd0f487f", "1042c7941", "174b5c85d", "175a18d5d", "175c12b5d", "105b29041", "1fd55557f", "1c0fc00",
        "117339ef9", "1ab69b62", "f45f43e2", "1080b2422", "14dc924d4", "91bc73a7", "ae66df92", "42dfcbfb",
        "17c95ac71", "a0bd444e", "1255a9ffc", "c8a1d890", "b71e7355", "1fa1526a9", "1d89e612", "7838fd12",
        "185878ff8", "1fe8b10", "1fd6b5152", "10466371b", "175e505f8", "174987366", "174ce161c", "10493cfe0",
        "1fdd1bf11"),
        TRICK: ("1fc0937f", "1043e141", "1758775d", "1753ca5d", "17551f5d", "1059f441", "1fd5557f", "1e5400",
        "17c0c87c", "148c85d1", "bf63160", "32871ca", "b5fe80c", "8bc93f1", "96eec0c", "7383522", "b770e0c",
        "1c889f75", "13d4e8f4", "128ca492", "14cf79f7", "1e171f", "1fca335c", "10517312", "175309f7", "17555a0f",
        "1753f7fe", "104ce58a", "1fd1aa14"),
}


def picture(text, dot=4, edge=4, ink="black", ground="white") -> Image.Image:
    rows = ROWS[text]
    side = len(rows)
    small = Image.new("1", (side + 2 * edge,) * 2, 1)
    for y, row in enumerate(rows):
        for x, bit in enumerate(f"{int(row, 16):0{side}b}"):
            small.putpixel((x + edge, y + edge), bit == "0")
    whole = Image.new("RGB", (small.width * dot,) * 2, ground)
    whole.paste(ink, mask=small.point(lambda on: not on).resize(whole.size, Image.Resampling.NEAREST))
    return whole
