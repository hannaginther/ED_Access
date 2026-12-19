import subprocess
from pathlib import Path

import numpy as np
import pytest

from route_metrics import search
from run_sensitivity import material


@pytest.mark.parametrize("values,flag", [
    ([29,17,12],False), ([35,17,18],True), ([33,15,18],True),
    ([30,0,30],True), ([28,20,8],True)])
def test_material(values,flag):
    assert material(np.array([30,17,13]),np.array(values))==flag


def test_order():
    assert material(np.array([18,17,1]),np.array([17,18,-1]))


def test_partial_edges_parallel_roads_and_closure(tmp_path):
    exe = tmp_path/"paths"
    source = Path(__file__).parents[1]/"scripts/route_metrics.cpp"
    subprocess.run(["c++","-std=c++17",str(source),"-o",str(exe)],check=True)
    roads = np.array([[0,1,4,2,22,0],[1,2,5,3,21,1],[1,2,9,2,23,0]],float)
    eds = np.array([[0,.25]])
    origins = np.array([[0,.75],[1,.8],[2,1]])
    result = search(exe,roads,eds,origins)[:,0]
    np.testing.assert_allclose(result,[[2,1,0,2,0],[7,3.9,4,3,2.4],[8,4.5,5,3,3]])
    roads[0,2] = np.inf
    assert np.isinf(search(exe,roads,eds,origins)[:,:,0]).all()
