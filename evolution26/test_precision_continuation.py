import pandas as pd
from .precision_advisory import choose
from .continuation_precision import OUT,BINARY

def test_direction_requires_independent_structure():
    rows=[('X+',True,False,.4,.5,.6),('X-',False,False,.9,.9,.9),('Y+',True,False,.6,.8,.7)]
    m=pd.DataFrame(rows,columns=['id','original','counter_ok','K1dir5','K2q25','K3q25']).set_index('id')
    m['symbol']=['X','X','Y']
    assert choose(m)==dict(K1='X+',K2='Y+',K3='Y+')
    m.loc['X-','counter_ok']=True
    assert choose(m)==dict(K1='X-',K2='Y+',K3='X-')
    assert choose(m[~m.original])=={}

def test_sealed_inputs_exclude_outcomes():
    from .continuation_precision import DIR,LOC,Y
    from .precision_advisory import bundle
    version,models=bundle()
    assert len(version)==64 and set(models)=={'K1','K2','K3'}
    for cols,targets in models.values():
        assert set(cols).isdisjoint(Y) and set(targets)==set(Y)
