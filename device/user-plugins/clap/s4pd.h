/* s4pd.h: the part of Pd's m_pd.h that a signal external needs, written out so that building one needs no Pd
 * source. It matches the S-4's /usr/lib/libpd-multi.so (OS 2.2.0): Pd 0.56.0, multi-instance (pd_this is a TLS
 * symbol), single precision (sys_getfloatsize() is 4: check it at run time before class_new).
 *
 * Only the stable start of each struct is declared. Pd allocates an object with the size its class was given, so an
 * object struct must start with a t_object at least as large as Pd's own: put padding after it. A signal's s_n,
 * s_vec and s_sr have been the first fields of t_signal in every Pd version. */
#ifndef S4PD_H
#define S4PD_H

#include <stddef.h>
#include <stdint.h>

typedef intptr_t t_int;
typedef float t_float, t_floatarg, t_sample;
typedef struct _class t_class;
typedef t_class *t_pd;
typedef struct _symbol {
    const char *s_name;
    t_pd *s_thing;
    struct _symbol *s_next;
} t_symbol;
typedef struct _gobj {
    t_pd g_pd;
    struct _gobj *g_next;
} t_gobj;
typedef struct _binbuf t_binbuf;
typedef struct _outlet t_outlet;
typedef struct _inlet t_inlet;
typedef struct _glist t_glist;
typedef struct _text {
    t_gobj te_g;
    t_binbuf *te_binbuf;
    t_outlet *te_outlet;
    t_inlet *te_inlet;
    short te_xpix, te_ypix, te_width;
    unsigned int te_type : 2;
} t_object;
typedef struct _signal {
    int s_n;
    t_sample *s_vec;
    t_float s_sr;
} t_signal;
typedef enum {
    A_NULL, A_FLOAT, A_SYMBOL, A_POINTER, A_SEMI, A_COMMA, A_DEFFLOAT, A_DEFSYM, A_DOLLAR, A_DOLLSYM, A_GIMME, A_CANT
} t_atomtype;
typedef t_int *(*t_perfroutine)(t_int *w);
typedef void *(*t_newmethod)(void);
typedef void (*t_method)(void);

#define CLASS_DEFAULT 0
#define CLASS_MAINSIGNALIN(c, type, field) class_domainsignalin(c, (int)offsetof(type, field))

extern t_class *class_new(t_symbol *name, t_newmethod newmethod, t_method freemethod, size_t size, int flags,
                          t_atomtype arg1, ...);
extern void class_addmethod(t_class *c, t_method fn, t_symbol *sel, t_atomtype arg1, ...);
extern void class_domainsignalin(t_class *c, int onset);
extern void *pd_new(t_class *cls);
extern t_outlet *outlet_new(t_object *owner, t_symbol *s);
extern t_inlet *signalinlet_new(t_object *owner, t_float f);
extern t_symbol *gensym(const char *s);
extern void dsp_add(t_perfroutine f, int n, ...);
extern t_float sys_getsr(void);
extern int sys_getfloatsize(void);
extern void post(const char *fmt, ...);
extern void pd_error(const void *object, const char *fmt, ...);
extern t_glist *canvas_getcurrent(void);
extern t_symbol *canvas_getdir(const t_glist *x);

#endif
