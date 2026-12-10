"""Run: python3 test_portdeck.py"""
import portdeck

out = "p100\ncnode\nf21\nn*:3000\nf22\nn[::1]:3000\np200\ncPython\nf3\nn127.0.0.1:8000\n"
rows = portdeck.parse_lsof(out)
assert rows == [
    {"pid": 100, "cmd": "node", "port": 3000, "addr": "*"},
    {"pid": 200, "cmd": "Python", "port": 8000, "addr": "127.0.0.1"},
], rows
assert portdeck.parse_lsof("") == []
print("ok")
