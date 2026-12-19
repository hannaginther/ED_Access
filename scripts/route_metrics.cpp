// A two-way, multi-edge Dijkstra search. Python supplies fixed road snaps.
// Only travel time orders the queue. Carry distance and class times on that path.
#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <queue>
#include <utility>
#include <vector>
using namespace std;

struct Road { double u, v, minutes, km, cls, bc; };
struct Snap { double edge, fraction; };
using Path = array<double, 5>; // minutes, km, CLASS 21/22 minutes, BC km
const Path unreachable = {INFINITY, NAN, NAN, NAN, NAN};

Path extend(Path p, const Road &r, double f) {
    if (f == 0) return p;  // a point exactly at a junction may still use it
    if (!isfinite(r.minutes) || !isfinite(p[0])) return unreachable;
    p[0] += r.minutes * f;
    p[1] += r.km * f;
    if (r.cls == 21) p[2] += r.minutes * f;
    if (r.cls == 22) p[3] += r.minutes * f;
    if (r.bc) p[4] += r.km * f;
    return p;
}
template<class T> vector<T> read_rows(int n) {
    vector<T> rows(n);
    if (!cin.read(reinterpret_cast<char*>(rows.data()), sizeof(T)*n)) exit(2);
    return rows;
}
int main(int argc, char **argv) {
    if (argc != 4) return 1;
    const auto roads = read_rows<Road>(stoi(argv[1]));
    const auto hospitals = read_rows<Snap>(stoi(argv[2]));
    const auto origins = read_rows<Snap>(stoi(argv[3]));
    vector<vector<pair<int,int>>> graph;
    for (int i=0; i<int(roads.size()); ++i) {
        auto r=roads[i];
        if (!isfinite(r.minutes)) continue;
        int u=r.u, v=r.v;
        if (int(graph.size()) <= max(u,v)) graph.resize(max(u,v)+1);
        graph[u].emplace_back(v,i);
        graph[v].emplace_back(u,i);
    }
    for (auto hospital:hospitals) {
        vector<Path> best(graph.size(), unreachable);
        using Entry = pair<double,int>;
        priority_queue<Entry, vector<Entry>, greater<Entry>> queue;
        auto relax = [&](int v, Path p) {
            if (v < int(best.size()) && p[0] < best[v][0]) {
                best[v]=p;
                queue.emplace(p[0],v);
            }
        };
        const auto &h=roads.at(hospital.edge);
        relax(h.u,extend({},h,hospital.fraction));
        relax(h.v,extend({},h,1-hospital.fraction));
        while (!queue.empty()) {
            auto [t,u]=queue.top();
            queue.pop();
            if (t != best[u][0]) continue;
            for (auto [v,i]:graph[u])
                if (t+roads[i].minutes < best[v][0])
                    relax(v,extend(best[u],roads[i],1));
        }
        for (auto origin:origins) {
            const auto &r=roads.at(origin.edge);
            auto at = [&](int v) {return v<int(best.size()) ? best[v] : unreachable;};
            Path p=extend(at(r.u),r,origin.fraction);
            Path q=extend(at(r.v),r,1-origin.fraction);
            if (q[0]<p[0]) p=q;
            if (hospital.edge==origin.edge && isfinite(r.minutes)) {
                auto direct=extend({},r,abs(origin.fraction-hospital.fraction));
                if (direct[0]<p[0]) p=direct;
            }
            cout.write(reinterpret_cast<const char*>(p.data()),sizeof(p));
        }
    }
}
