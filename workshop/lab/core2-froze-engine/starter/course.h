#pragma once
// A short practice course. Each pair of column indices is inclusive.
// The jump arcs and recovery point are exercised by the replay in game.cpp.
namespace froze {
constexpr int columns=64, width=columns*20;
constexpr int finish=width-68, checkpoint=628;
struct Ledge { int first,last,row; };
constexpr Ledge ground[]={{0,13,10},{16,34,10},{37,44,9},{47,63,10}};
constexpr int pickups[]={132,292,500,704,914,1124};
constexpr int count=sizeof(pickups)/sizeof(pickups[0]);
inline bool solid(int col,int row){
    if(row<0 || row>=12) return false;
    for(auto ledge:ground)
        if(col>=ledge.first && col<=ledge.last && row>=ledge.row) return true;
    return false;
}
}
namespace froze {
inline int pickupY(int i) {
    constexpr int heights[]={187,121,187,115,90,187};
    return heights[i];
}
}
