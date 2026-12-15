#ifdef NDEBUG
#error "fire-pair-test requires enabled assertions"
#endif

#include "../fire-pair.h"
#include <cassert>
#include <cstdio>
#include <string>

using namespace firepair;
using std::string;

// An anonymous file survives reconstruction of the in-memory journal.
struct Disk {
  FILE *file = tmpfile();
  unsigned writes = 0;
  size_t readLimit = sizeof(Journal);
  ~Disk() { fclose(file); }
  bool write(const Journal &data) {
    ++writes;
    rewind(file);
    return fwrite(&data, sizeof data, 1, file) == 1 && fflush(file) == 0;
  }
  bool read(Journal &data) {
    rewind(file);
    return fread(&data, 1, readLimit, file) == sizeof data;
  }
  bool verify(const Journal &data) {
    Journal check{};
    return read(check) && !memcmp(&check, &data, sizeof data);
  }
};

int main() {
  Disk disk;
  assert(disk.file);
  uint8_t local[] = {2,0,0,0,0,1};
  string nonce(32, 'b');
  string base = R"({"mac":"020000000001","v":1,"nonce":")" + nonce + R"(","generation":1,)";
  string stage = base + R"("action":"stage","peer":"020000000002","channel":13,"pmk":")" +
                 string(31, 'a') + R"(1","lmk":")" + string(31, 'c') + R"(2"})";
  string activate = base + R"("action":"activate"})";
  Pair p{}, a{};
  auto replace = [](string s, string from, string to) {
    return s.replace(s.find(from), from.size(), to);
  };
  for (auto bad : {stage + "{}", stage + string(513, ' '), stage.substr(0, stage.size()-1),
                   replace(stage, "}", ",}"), replace(stage, "}", R"(,"v":1})"),
                   replace(stage, "}", R"(,"role":"node2"})"), replace(stage, "13", "14"),
                   replace(stage, "13", "0"), replace(stage, "13", "1.0"),
                   replace(stage, "13", "01"), replace(stage, "13", R"("1")"),
                   replace(stage, "0001", "0003"), replace(stage, "0002", "0001"),
                   replace(stage, "020000000002", "000000000000"),
                   replace(stage, "020000000002", "030000000002"),
                   replace(stage, "aaa", "Aa0"), replace(stage, "aaa", "aa"),
                   replace(stage, "aaa", string(3, '\0')), replace(stage, "aaa", "aaaa"),
                   replace(stage, string(31,'c')+"2", string(31,'a')+"1"),
                   replace(stage, "aaa1", "aaaa"), replace(stage, "v\":1", "v\":2"),
                   replace(stage, "generation\":1", "generation\":4294967296"),
                   replace(stage, "generation\":1", "generation\":0"),
                   replace(activate, "}", R"(,"pmk":""})")}) {
    assert(!parse(bad, nonce, local, p));
  }
  assert(!parse(stage, string(32,'c'), local, p));
  assert(!parse(stage, "", local, p));
  assert(parse(replace(stage, "generation\":1", "generation\":4294967295"), nonce, local, p));
  assert(p.generation == UINT32_MAX);
  assert(parse(stage, nonce, local, p) && parse(activate, nonce, local, a));
  Journal j{};
  auto reboot = [&] {
    j = {};
    assert(disk.read(j) && j.valid(local));
  };
  assert(!j.apply(a, disk));
  assert(View(j.apply(p, disk)) == "staged");
  reboot();
  assert(!j.active.generation && View(j.apply(p, disk)) == "staged" && disk.writes == 1);
  Pair conflict = p;
  conflict.channel = 1;
  assert(!j.apply(conflict, disk));
  assert(View(j.apply(a, disk)) == "active");
  reboot();
  assert(View(j.apply(p, disk)) == "active" && View(j.apply(a, disk)) == "active");
  assert(!j.apply(conflict, disk) && disk.writes == 2);
  Pair next = p;
  next.generation = 3;
  next.pmk[1] ^= 1;
  next.lmk[2] ^= 2;
  assert(View(j.apply(next, disk)) == "staged");
  reboot();
  assert(j.active.generation == 1 && j.staged.generation == 3);
  conflict.generation = 2;
  assert(!j.apply(conflict, disk));
  Pair promote = a;
  promote.generation = 3;
  disk.readLimit = sizeof(Journal) - 1;
  assert(!j.apply(promote, disk) && j.active.generation == 1);
  disk.readLimit = sizeof(Journal);
  reboot();
  assert(j.previous.generation == 1 && j.active.generation == 3);
  assert(!j.apply(p, disk) && !j.apply(a, disk));
  assert(View(j.apply(promote, disk)) == "active");
  next.peer[5] = 3;
  next.generation = promote.generation = 4;
  assert(View(j.apply(next, disk)) == "staged");
  assert(View(j.apply(promote, disk)) == "active");
  reboot();
  assert(!j.previous.generation && j.active.peer[5] == 3);
  j.active.channel = 0;
  assert(!j.valid(local));
}
