/** @file bad.cpp
 *  @brief Seeds that the C and C++ query packs report.
 */
#include "bad.hpp"

bool equal(double a, double b) {
    return a == b;
}

int mix(unsigned int u, int s) {
    return u < s ? 1 : 0;
}

int narrow(long x) {
    int y = x;
    return y;
}

int fact(int n) {
    return n == 0 ? 1 : n * fact(n - 1);
}

int divide(int a, int b) {
    return a / b;
}
