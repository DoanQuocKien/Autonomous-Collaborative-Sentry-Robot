import pickle, io, sys
ALLOW={("numpy.core.multiarray","_reconstruct"),("numpy.core.multiarray","scalar"),("numpy","ndarray"),("numpy","dtype"),("numpy._core.multiarray","_reconstruct"),("numpy._core.multiarray","scalar"),("collections","OrderedDict"),("builtins","set"),("builtins","slice"),("_codecs","encode")}
class U(pickle.Unpickler):
    def find_class(s,m,n):
        if (m,n) in ALLOW: return super().find_class(m,n)
        raise pickle.UnpicklingError("blocked %s.%s"%(m,n))
def load(p):
    with open(p,"rb") as f: return U(f).load()
