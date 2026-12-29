// SPDX-License-Identifier: CERN-OHL-W-2.0
#include "fw_gtest.hpp"
#include <gtest/gtest.h>
#include <gmock/gmock.h>
#include <array>
#include <functional>
#include <map>
#include <tuple>
#include <vector>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <string>
#include <aecp_latency_policy.hpp>
#include "aecp_callback_inputs.hpp"
extern "C" {
#include "aecp.h"
#include "aecp_image.h"
#include "aecp_state.h"
#include "aecp_internal.h"
#include "aecp_entity_gen.h"
#ifdef AECP_TEST_NVM
#include "aecp_nvm.h"
#define _Static_assert static_assert
#include "nvm_store.h"
#undef _Static_assert
#include "host/nvm_fmodel.h"
#endif
#ifdef AECP_TEST_MAILBOX
#include "aecp_mbx.h"
#include "aecp_face.h"
#include "mbx_model.h"
#endif
#ifdef AECP_TEST_APP
#include "ctrl_app_aecp.h"
#include "acmp_nvm.h"
#include "srp_mbx.h"
#endif
#include "mbx.h"
}
// The core under test is given AECP_TEST_INTERFACES interfaces, so it is compiled at that many: its contract's, and
// so the shape whose costs it charges (THE SHAPES, ctrl_loop.h; aecp.h, AECP_ATTEMPT_US; #894's retry-cost ruling,
// item 1). aecp_arms.core_arm gives each arm its interfaces' own contract; one at another's fails here.
static_assert(MBX_N_IF==AECP_TEST_INTERFACES,
              "THE SHAPES: the host arm's mailbox contract (MBX_N_IF) is not at its interfaces (AECP_TEST_INTERFACES)");
#ifdef AECP_TEST_APP
#include "acmp_fake.hpp"
#endif



FW_TALLY_LABEL("AECP core");
//! A mapping compared coordinate for coordinate, and printed so (the store's records, #923).
static bool operator==(const aecp_mapping &x,const aecp_mapping &y) {
    return x.stream==y.stream&&x.channel==y.channel&&x.cluster==y.cluster&&x.cluster_channel==y.cluster_channel;
}
static void PrintTo(const aecp_mapping &r,std::ostream *os) {
    *os<<"{"<<r.stream<<","<<r.channel<<","<<r.cluster<<","<<r.cluster_channel<<"}";
}
using Bytes = std::vector<uint8_t>;
using testing::_;
using testing::Return;
using testing::NiceMock;
namespace {
constexpr uint64_t ENTITY=0x020000fffe000001;
constexpr uint64_t MAC=0x020000000001;
constexpr uint64_t CTLR=0x1020304050607080;
constexpr uint64_t CMAC=0x020000000081;
uint64_t get(const uint8_t *b,unsigned n) { uint64_t v=0;while(n--) v=(v<<8)|*b++;return v; }
uint64_t get(const Bytes& b,size_t at,unsigned n) { return get(b.data()+at,n); }
void put(uint8_t *b,uint64_t v,unsigned n) { for(unsigned k=0;k<n;++k) b[k]=v>>(8*(n-k-1)); }
void put(Bytes& b,size_t at,uint64_t v,unsigned n) { put(b.data()+at,v,n); }
Bytes target(unsigned type,unsigned index,size_t size=4) { Bytes v(size);put(v,0,type,2);put(v,2,index,2);return v; }
Bytes command(unsigned cmd,Bytes body={},uint64_t controller=CTLR,unsigned interface=0,unsigned msg=0) {
    Bytes b(38+body.size());
    put(b,0,MAC+interface,6);put(b,6,CMAC,6);put(b,12,0x22f0,2);
    b[14]=0xfb;b[15]=msg;put(b,16,12+body.size(),2);put(b,18,ENTITY,8);
    put(b,26,controller,8);put(b,34,0x1234,2);put(b,36,cmd,2);
    std::copy(body.begin(),body.end(),b.begin()+38);return b;
}
struct Ports {
    MOCK_METHOD(bool,Send,(unsigned,const uint8_t *,size_t,uint32_t));
    MOCK_METHOD(uint32_t,Now,());
    MOCK_METHOD(uint32_t,Random,());
    MOCK_METHOD(void,Timer,(bool,uint32_t));
    MOCK_METHOD(bool,Stream,(unsigned,uint16_t,uint16_t,aecp_stream_info *));
    MOCK_METHOD(bool,Avb,(unsigned,uint16_t,aecp_avb_info *));
    MOCK_METHOD(bool,Path,(unsigned,uint16_t,uint64_t *,size_t,size_t *));
    MOCK_METHOD(bool,Counters,(unsigned,uint16_t,uint16_t,aecp_counters *));
    MOCK_METHOD(void,Changed,(aecp_change,uint16_t,uint16_t));
    MOCK_METHOD(void,Start,(uint16_t,bool));
    MOCK_METHOD(bool,Format,(uint16_t,uint16_t,uint64_t));
    MOCK_METHOD(uint32_t,AvailableIndex,(unsigned));
    MOCK_METHOD(bool,Applied,());
    MOCK_METHOD(unsigned,Edit,(bool,uint16_t,uint16_t,std::vector<aecp_mapping>));
};
struct Core : testing::Test {
    aecp a{};
    std::array<aecp_descriptor,AECP_ENTITY_DESCRIPTORS> descriptors{};
    std::array<uint8_t,AECP_ENTITY_VALUE_BYTES> values{};
    std::array<aecp_event,AECP_ENTITY_DESCRIPTORS> events{};
    std::array<uint32_t,32> latency{};
    aecp_model model{};
    NiceMock<Ports> mock;
    uint32_t ms=0;
    bool room=true;
    bool bound=false;
    bool streaming=false;
    bool observations=true;
    std::vector<bool> briefs; // each stream observation's brief flag, as the core asked it (#894)
    // #665: a response zeroes and writes only the bytes it sends, so each is
    // built over whatever the last one left: the clock port fills the idle
    // buffer with this, and every test's expected bytes see through it.
    uint8_t poison=0xa5;
    std::vector<std::pair<unsigned,Bytes>> sent;
    std::vector<uint32_t> completions;
    std::array<aecp_mapping,64> input{},output{};
    std::array<aecp_map,2> maps{};
    aecp_ports ports{};
    aecp_config cfg{};
    void SetUp() override {
        ASSERT_TRUE(aecp_image_load(&model,aecp_entity_image,sizeof aecp_entity_image,AECP_ENTITY_CRC,
                                  descriptors.data(),descriptors.size(),values.data(),values.size()));
        ports={&mock,
          [](void*p,unsigned i,const uint8_t*b,size_t n,uint32_t c){return static_cast<Ports*>(p)->Send(i,b,n,c);},
          [](void*p){return static_cast<Ports*>(p)->Now();},
          [](void*p){return static_cast<Ports*>(p)->Random();},
          [](void*p,bool b,uint32_t n){static_cast<Ports*>(p)->Timer(b,n);},
          [](void*p,unsigned i,uint16_t t,uint16_t d,aecp_stream_info*v){return static_cast<Ports*>(p)->Stream(i,t,d,v);},
          [](void*p,unsigned i,uint16_t d,aecp_avb_info*v){return static_cast<Ports*>(p)->Avb(i,d,v);},
          [](void*p,unsigned i,uint16_t d,uint64_t*v,size_t n,size_t*c){return static_cast<Ports*>(p)->Path(i,d,v,n,c);},
          [](void*p,unsigned i,uint16_t t,uint16_t d,aecp_counters*v){return static_cast<Ports*>(p)->Counters(i,t,d,v);},
          [](void*p,aecp_change k,uint16_t t,uint16_t d){static_cast<Ports*>(p)->Changed(k,t,d);},
          [](void*p,uint16_t d,bool b){static_cast<Ports*>(p)->Start(d,b);},
          [](void*p,uint16_t t,uint16_t d,uint64_t f){return static_cast<Ports*>(p)->Format(t,d,f);},
          [](void*p,unsigned i){return static_cast<Ports*>(p)->AvailableIndex(i);},
          [](void*p){return static_cast<Ports*>(p)->Applied();},
          nullptr,nullptr,nullptr};
        ON_CALL(mock,Format).WillByDefault([this](uint16_t type,uint16_t index,uint64_t proposed){
            auto &d=desc(type,index);uint64_t declared=get(d.defaults+74,8);
            if((declared>>56)!=2)return proposed==declared;
            constexpr uint64_t mask=(uint64_t(1023)<<22)|(uint64_t(1)<<52);
            unsigned channels=(proposed>>22)&1023;
            bool family=channels==1||channels==2||channels==4||channels==6||channels==8;
            return !(proposed&(uint64_t(1)<<52))&&(proposed&~mask)==(declared&~mask)&&
                (type==5?family:channels==((declared>>22)&1023));
        });
        ON_CALL(mock,Send).WillByDefault([this](unsigned i,const uint8_t*p,size_t n,uint32_t c){
            EXPECT_GE(n,size_t{AECP_HEADER_BYTES})<<"AECP's shortest frame, which T_egress counts in its ring (#1121)";
            if(room) { sent.emplace_back(i,Bytes(p,p+n)); completions.push_back(c); } return room;});
        ON_CALL(mock,Now).WillByDefault([this]{
            if(!a.response_owed&&!a.notify)std::memset(a.response,poison,sizeof a.response);
            return ms;});
        ON_CALL(mock,Random).WillByDefault(Return(12345));
        ON_CALL(mock,Applied).WillByDefault(Return(true));
        ON_CALL(mock,Stream).WillByDefault([this](unsigned,uint16_t,uint16_t,aecp_stream_info*v){
            briefs.push_back(v->brief);
            *v={0x0102030405060708,0x91e0f0000101,0x8877665544332211,0xff000000,12345,7,2,9,3,4,bound,streaming,v->brief};
            return observations;});
        ON_CALL(mock,Avb).WillByDefault([this](unsigned,uint16_t,aecp_avb_info*v){
            *v={0x0123456789abcdef,123456,0,7,3,2};return observations;});
        ON_CALL(mock,Path).WillByDefault([this](unsigned,uint16_t,uint64_t*v,size_t,size_t*n){
            *n=2;v[0]=0x0123456789abcdef;v[1]=0xfedcba9876543210;return observations;});
        ON_CALL(mock,Counters).WillByDefault([this](unsigned,uint16_t,uint16_t,aecp_counters*v){
            v->valid=0xf3f;for(unsigned n=0;n<32;++n)v->value[n]=0x10203000+n;return observations;});
        maps[0]={14,0,0,8,input.data(),0,input.size(),nullptr,0};
        maps[1]={15,0,0,8,output.data(),0,output.size(),nullptr,0};
        cfg={ENTITY,{MAC,MAC+1},AECP_TEST_INTERFACES,&model,maps.data(),maps.size(),events.data(),latency.data(),
             nullptr,0u,nullptr,false,false};
        ASSERT_TRUE(aecp_init(&a,&cfg,&ports));aecp_open(&a);
    }
    aecp_descriptor& desc(unsigned type,unsigned index=0) {
        auto it=std::find_if(descriptors.begin(),descriptors.end(),[=](auto&d){return d.type==type&&d.index==index;});
        if(it==descriptors.end()) { throw std::runtime_error("fixture descriptor absent"); } return *it;
    }
    void drain() { for(unsigned n=0;n<150;++n){
        bool busy=aecp_poll(&a);
        for(auto c:completions)aecp_tx_complete(&a,c,ms);
        completions.clear();if(!busy)break;
    } }
    Bytes ask(unsigned cmd,Bytes body={},unsigned status=0,uint64_t controller=CTLR,unsigned interface=0) {
        sent.clear();auto b=command(cmd,body,controller,interface);aecp_rx(&a,interface,b.data(),b.size());drain();
        if(sent.empty()){ADD_FAILURE()<<"command produces a response: "<<cmd;return Bytes(200);}
        auto out=sent.front().second;
        EXPECT_EQ(get(out,16,2)>>11,status)<<"status for command "<<cmd;
        EXPECT_EQ(get(out,16,2)&0x7ff,out.size()-26)<<"response length describes all emitted bytes";
        EXPECT_EQ(get(out,0,6),CMAC)<<"response addresses the requesting MAC";
        EXPECT_EQ(get(out,6,6),MAC+interface)<<"response uses the ingress interface MAC";
        EXPECT_EQ(get(out,26,8),controller)<<"response retains controller identity";
        EXPECT_EQ(get(out,34,2),0x1234u)<<"response retains transaction sequence";
        return out;
    }
    void register_controller(uint64_t id=CTLR,unsigned interface=0){ask(36,{},0,id,interface);}
    // #904, #894: the keys port 0 of `type` accepts as it is, each in a legal mapping: at the output port each
    // STREAM_OUTPUT's channels to the port's cluster 0, at the input port each of its clusters' channels from stream
    // input 0's channel 0. None where the port's maps are static or it has no cluster.
    std::vector<aecp_mapping> accepted_keys(unsigned type) {
        std::vector<aecp_mapping> keys;
        auto &port=desc(type);
        unsigned clusters=get(port.value+12,2),base=get(port.value+14,2);
        if(get(port.value+16,2)!=0||clusters==0)return keys;
        for(auto &d:descriptors){
            if(d.configuration!=a.configuration)continue;
            uint64_t format=get(d.value+74,8);
            unsigned width=type==15u&&d.type==6u&&(format>>56)==2u?(format>>22)&1023:0;
            for(unsigned c=0;c<width;++c)keys.push_back({d.index,uint16_t(c),0,0});
        }
        for(unsigned k=0;type==14u&&k<clusters;++k){
            for(unsigned c=0;c<get(desc(20,base+k).value+84,2);++c)keys.push_back({0,0,uint16_t(k),uint16_t(c)});
        }
        return keys;
    }
    // An ADD or REMOVE (`cmd`) of `rows` at port 0 of `type`, with its status.
    Bytes edit_map(unsigned cmd,unsigned type,const std::vector<aecp_mapping> &rows,unsigned status) {
        Bytes body=target(type,0,8+8*rows.size());put(body,4,rows.size(),2);
        for(size_t k=0;k<rows.size();++k){
            put(body,8+8*k,rows[k].stream,2);put(body,10+8*k,rows[k].channel,2);
            put(body,12+8*k,rows[k].cluster,2);put(body,14+8*k,rows[k].cluster_channel,2);
        }
        return ask(cmd,body,status);
    }
    //! The integrator's map store (#923): the edit port, each call's mappings decoded from its wire records and
    //! picks, to the mock's Edit (AECP_SUCCESS unless a test says otherwise).
    void store() {
        ports.edit=[](void*p,bool remove,uint16_t type,uint16_t index,const uint8_t*records,const uint8_t*pick,size_t n){
            std::vector<aecp_mapping> rows;
            for(size_t k=0;k<n;++k){
                const uint8_t *r=records+8*(pick!=nullptr?pick[k]:k);
                rows.push_back({uint16_t(get(r,2)),uint16_t(get(r+2,2)),uint16_t(get(r+4,2)),uint16_t(get(r+6,2))});
            }
            return static_cast<Ports*>(p)->Edit(remove,type,index,rows);};
    }
    static bool same_rows(const aecp_map &m,const std::vector<aecp_mapping> &want) {
        return m.count==want.size()&&std::equal(want.begin(),want.end(),m.rows,[](auto &x,auto &y){
            return x.stream==y.stream&&x.channel==y.channel&&x.cluster==y.cluster&&x.cluster_channel==y.cluster_channel;});
    }
    // #665: aecp_find answers from the index aecp_init builds of the model's
    // keys, and the firmware never rewrites a key after it. A case that does
    // rebuilds the index with its change, and TearDown fails one that does not.
    template<class Change> void rekey(Change change) { change();aecp_index(&a); }
    // The first key aecp_find answers differently from a scan of the model in
    // its order, or "" when there is none: each descriptor's own key, then
    // every small key of each indexed configuration and one past them.
    std::string stale_key() {
        const aecp_model *m=a.cfg.model;
        if(m==nullptr) { return {}; }
        auto scan=[m](unsigned c,unsigned t,unsigned i)->aecp_descriptor* {
            for(size_t n=0;n<m->count;++n) {
                auto &d=m->descriptors[n];
                if(d.configuration==c&&d.type==t&&d.index==i) { return &d; }
            }
            return nullptr;
        };
        auto differs=[&](unsigned c,unsigned t,unsigned i) {
            return aecp_find(&a,uint16_t(c),uint16_t(t),uint16_t(i))!=scan(c,t,i);
        };
        auto key=[](unsigned c,unsigned t,unsigned i) {
            return "configuration "+std::to_string(c)+", type "+std::to_string(t)+", index "+std::to_string(i);
        };
        for(size_t n=0;n<m->count;++n) {
            auto &d=m->descriptors[n];
            if(differs(d.configuration,d.type,d.index)) { return key(d.configuration,d.type,d.index); }
        }
        for(unsigned c=0;c<=AECP_INDEXED_CONFIGURATIONS;++c) {
            for(unsigned t=0;t<=AECP_DESCRIPTOR_TYPES;++t) {
                for(unsigned i=0;i<=m->count;++i) {
                    if(differs(c,t,i)) { return key(c,t,i); }
                }
            }
        }
        return {};
    }
    void TearDown() override {
        EXPECT_EQ(stale_key(),"")<<"aecp_find finds each key where the model holds it: "
                                   "a key changed after aecp_init needs aecp_index";
    }
    //! Milan v1.2 5.4.4.2 MVU SET_SYSTEM_UNIQUE_ID and its response.
    Bytes set_system_id(uint64_t value,uint64_t controller=CTLR) {
        Bytes body={0xc5,0x0a,0xc1,0,0,0,0,0};put(body,4,1,2);body.resize(16);put(body,8,value,8);
        auto p=command(0x001b,body,controller,0,6);sent.clear();aecp_rx(&a,0,p.data(),p.size());drain();
        if(sent.empty()){ADD_FAILURE()<<"SET_SYSTEM_UNIQUE_ID has a response";return Bytes(200);}
        return sent.front().second;
    }
};
}

namespace {
//! #584: the core with every dynamic map pool the image's shape generates, so each STREAM_PORT_INPUT can be
//! enumerated and edited as a controller sees it (the platform composes the same pools, plat/ctrl_plat.c).
struct Inputs : Core {
    aecp_mapping rows[AECP_ENTITY_MAP_ROWS]{};
    aecp_map pools[AECP_ENTITY_MAPS]=AECP_ENTITY_MAPS_INIT(rows);
    void SetUp() override {
        Core::SetUp();cfg.maps=pools;cfg.map_count=AECP_ENTITY_MAPS;
        ASSERT_TRUE(aecp_init(&a,&cfg,&ports));aecp_open(&a);
    }
    //! READ_DESCRIPTOR of configuration 0's (type, index): the descriptor's bytes as they leave on the wire.
    Bytes read(unsigned type,unsigned index) {
        Bytes b(8);put(b,4,type,2);put(b,6,index,2);auto out=ask(4,b);
        return out.size()>42?Bytes(out.begin()+42,out.end()):Bytes{};
    }
    //! The CONFIGURATION descriptor's count of `type` (IEEE 1722.1-2021 7.2.2: descriptor_counts).
    unsigned count(unsigned type) {
        auto c=read(1,0);unsigned n=get(c.data()+70,2),at=get(c.data()+72,2);
        for(unsigned k=0;k<n;++k)if(get(c.data()+at+4*k,2)==type)return get(c.data()+at+4*k+2,2);
        return 0;
    }
    //! Every STREAM_PORT_INPUT index, as a controller enumerates them: CONFIGURATION, then each AUDIO_UNIT's
    //! number_of_stream_input_ports and base_stream_input_port (IEEE 1722.1-2021 7.2.3, Table 7-6).
    std::vector<unsigned> input_ports() {
        std::vector<unsigned> out;
        for(unsigned u=0;u<count(2);++u){
            auto unit=read(2,u);if(unit.size()<76)continue;
            for(unsigned k=0;k<get(unit.data()+72,2);++k)out.push_back(get(unit.data()+74,2)+k);
        }
        return out;
    }
    Bytes page(unsigned index) { return ask(43,target(14,index,8)); }
    Bytes rows_of(unsigned index,const Bytes &from,unsigned n) {
        Bytes b=target(14,index,8+8*n);put(b,4,n,2);
        std::copy(from.begin()+50,from.begin()+50+8*n,b.begin()+8);return b;
    }
};
}

// #584 (Milan v1.2 5.3.3.8 and 5.3.3.9; IEEE 1722.1-2021 7.2.13 and 7.2.16): the entity-model check a controller
// makes. Every STREAM_PORT_INPUT the CONFIGURATION advertises, read over AECP, owns at least one AUDIO_CLUSTER and no
// AUDIO_MAP, and each of its clusters is served and carries one channel.
TEST_F(Inputs, EveryStreamPortInputOwnsAMonoCluster)
{
    const auto ports=input_ports();
    ASSERT_GT(count(5),0u)<<"every tracked configuration has a STREAM_INPUT";
    ASSERT_FALSE(ports.empty())<<"its AUDIO_UNIT lists a STREAM_PORT_INPUT";
    for(unsigned p:ports){
        auto port=read(14,p);ASSERT_GE(port.size(),20u)<<"STREAM_PORT_INPUT "<<p<<" is served";
        unsigned clusters=get(port.data()+12,2),base=get(port.data()+14,2);
        EXPECT_GE(clusters,1u)<<"STREAM_PORT_INPUT "<<p<<" owns an AUDIO_CLUSTER (Milan v1.2 5.3.3.8)";
        EXPECT_EQ(get(port.data()+16,2),0u)<<"STREAM_PORT_INPUT "<<p<<" owns no AUDIO_MAP (Milan v1.2 5.3.3.9)";
        for(unsigned k=0;k<clusters;++k){
            auto c=read(20,base+k);ASSERT_GE(c.size(),86u)<<"AUDIO_CLUSTER "<<base+k<<" is served";
            EXPECT_EQ(get(c.data()+84,2),1u)<<"AUDIO_CLUSTER "<<base+k<<" carries one channel";
        }
    }
}

// #584 (Milan v1.2 5.4.2.26 to 5.4.2.28): on every STREAM_PORT_INPUT, REMOVE_AUDIO_MAPPINGS of a non-empty list - the
// mappings GET_AUDIO_MAP returns, one added first where the port holds none - succeeds, leaves the port's page empty,
// and the same list is added back.
TEST_F(Inputs, EveryStreamPortInputRemovesANonEmptyList)
{
    const auto ports=input_ports();
    ASSERT_FALSE(ports.empty())<<"its AUDIO_UNIT lists a STREAM_PORT_INPUT";
    for(unsigned p:ports){
        auto out=page(p);unsigned n=get(out,46,2);
        if(n==0){
            Bytes add=target(14,p,16);put(add,4,1,2);put(add,8,p,2);ask(44,add);
            out=page(p);n=get(out,46,2);
        }
        ASSERT_GE(n,1u)<<"STREAM_PORT_INPUT "<<p<<" holds a mapping to remove";
        const Bytes list=rows_of(p,out,n);
        ask(45,list);
        EXPECT_EQ(get(page(p),46,2),0u)<<"STREAM_PORT_INPUT "<<p<<": the removed list leaves the page empty";
        ask(44,Bytes(list));
        EXPECT_EQ(get(page(p),46,2),n)<<"STREAM_PORT_INPUT "<<p<<": the same list is added back";
    }
}

#ifdef AECP_TEST_NVM
namespace {
struct Nvm : Core {
    aecp_nvm owner{};
    aecp_value names[AECP_ENTITY_NAMES]=AECP_ENTITY_NAMES_INIT;
    aecp_name_run runs[AECP_ENTITY_NAME_RUNS]=AECP_ENTITY_NAME_RUNS_INIT;
    aecp_mapping rows[AECP_ENTITY_MAP_ROWS]{}, scratch[AECP_ENTITY_MAP_MAX]{};
    aecp_map pools[AECP_ENTITY_MAPS]=AECP_ENTITY_MAPS_INIT(rows);
    void SetUp() override {
        Core::SetUp();cfg.maps=pools;cfg.map_count=AECP_ENTITY_MAPS;
        ASSERT_TRUE(aecp_init(&a,&cfg,&ports));
        aecp_nvm_init(&owner,&a,runs,AECP_ENTITY_NAME_RUNS,scratch,AECP_ENTITY_MAP_MAX);
        nvm_fmodel_blank();nvm_fmodel_power_on();
        nvm_fmodel_window(NVM_SLOT_A,NVM_SLOT_B+NVM_SLOT_BYTES);
        nvm_fmodel_times(1000,100);
    }
    void boot() { nvm_store_boot(&nvm_fmodel_port,&owner.port); }
    Bytes latch(unsigned g,unsigned i,size_t size) {
        Bytes b(size);EXPECT_TRUE(owner.port.latch(&owner,g,i,b.data(),size));return b;
    }
    void save() {
        while(aecp_nvm_poll(&owner)){}
        ASSERT_TRUE(nvm_store_commit_now());
        for(unsigned n=0;n<10000&&nvm_store_status()->phase!=NVM_P_IDLE;++n){
            nvm_store_service();nvm_fmodel_advance_us(100);
        }
        ASSERT_EQ(nvm_store_status()->phase,NVM_P_IDLE);ASSERT_EQ(nvm_store_status()->commits_ok,1u);
    }
};
}

TEST_F(Nvm, ShapePoolsAndNameOrdinalsMatchSavedRecords)
{
    ASSERT_EQ(AECP_ENTITY_NAMES,MILAN_NVM3_N_NAME);
    for(auto &m:pools){
        auto r=nvm_rec_of(m.type==14?NVM_G_MAPI:NVM_G_MAPO,m.index);
        ASSERT_TRUE(r.ok);EXPECT_EQ(r.plen,m.capacity*8);EXPECT_LE(m.count,8u);
        for(size_t k=0;k<m.count;++k){EXPECT_EQ(m.rows[k].stream,m.index);EXPECT_EQ(m.rows[k].channel,k);}
    }
    for(unsigned i=0;i<AECP_ENTITY_NAMES;++i){
        auto b=latch(NVM_G_NAME,i,64);auto &d=desc(names[i].type,names[i].index);
        unsigned offset=names[i].type==0?(names[i].name==0?48:180):4;
        EXPECT_EQ(b,Bytes(d.defaults+offset,d.defaults+offset+64));
    }
}

TEST_F(Nvm, WholeMapFramingAndEmptySetAreDistinct)
{
    auto &m=pools[0];auto initial=latch(NVM_G_MAPI,0,m.capacity*8);
    Bytes erased(initial.size(),0xff);
    for(unsigned bad: {0xff00,0xfeff,0xfffe,0xffff}){
        auto b=erased;put(b,0,bad,2);put(b,2,0,6);
        EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPI,0,b.data(),b.size()),NVM_REFUSED);
        EXPECT_EQ(latch(NVM_G_MAPI,0,b.size()),initial);
    }
    auto b=erased;std::copy(initial.begin(),initial.begin()+8,b.end()-8);
    EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPI,0,b.data(),b.size()),NVM_REFUSED);
    EXPECT_EQ(latch(NVM_G_MAPI,0,b.size()),initial)<<"a hole cannot touch the current map";
    b=erased;b.back()=0;
    EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPI,0,b.data(),b.size()),NVM_REFUSED);
    EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPI,0,erased.data(),erased.size()),NVM_APPLIED);
    EXPECT_EQ(m.count,0u)<<"all UNUSED is an intentional empty set";
    EXPECT_EQ(owner.port.rollback(&owner,NVM_W_D3),0);EXPECT_EQ(latch(NVM_G_MAPI,0,initial.size()),initial);
}

TEST_F(Nvm, AcceptedStateSurvivesTheRealStorePowerCycle)
{
    boot();ASSERT_EQ(nvm_store_status()->terminal,NVM_T_BLANK);
    EXPECT_TRUE(owner.released);EXPECT_FALSE(a.open)<<"release queues permission; no protocol input inside a port";
    ON_CALL(mock,Changed).WillByDefault([this](aecp_change k,uint16_t t,uint16_t i){aecp_nvm_changed(&owner,k,t,i);});
    aecp_open(&a);
    auto name=target(0,0,72);put(name,4,1,2);std::fill(name.begin()+8,name.end(),0x5a);ask(16,name);
    auto p=target(6,0,84);put(p,4,0x20000000,4);put(p,24,1500000,4);ask(14,p);
    auto remove=target(14,0,16);put(remove,4,1,2);put(remove,10,7,2);put(remove,12,7,2);ask(45,remove);
    EXPECT_FALSE(nvm_store_status()->dirty)<<"port callbacks only queue persistence intent";
    auto input=latch(NVM_G_MAPI,0,pools[0].capacity*8);
    save();
    a.open=false;ASSERT_TRUE(aecp_restore_defaults(&a));owner.released=false;nvm_fmodel_power_on();boot();
    ASSERT_EQ(nvm_store_status()->terminal,NVM_T_COMPLETE);EXPECT_TRUE(owner.released);
    EXPECT_EQ(latch(NVM_G_MAPI,0,input.size()),input);
    EXPECT_EQ(latch(NVM_G_NAME,1,64),Bytes(64,0x5a));
    auto latency=latch(NVM_G_PTOF,0,4);EXPECT_EQ(get(latency,0,4),1500000u);
    for(unsigned group:{NVM_G_SUID,NVM_G_MCR}){
        auto r=nvm_rec_of(group,0);ASSERT_TRUE(r.ok);
        EXPECT_TRUE(nvm_all_erased(nvm_store_stage()+NVM_KLJ_HDR+r.off,NVM_REC_HDR+r.plen))<<"DR5 reserved span";
    }
}

// #920: a SET_NAME of every user-settable name, each acknowledged, is saved and restored after a power cycle
// (Milan v1.2 5.3.13). Each name's record id is layout 3's (nvm_layout3.h): the names follow every other block, so
// at 1x1/1if the ordinals from 34 on have ids from 256 on, and every one must reach the store, once.
TEST_F(Nvm, EveryAcknowledgedNameSurvivesTheRealStorePowerCycle)
{
    boot();ASSERT_EQ(nvm_store_status()->terminal,NVM_T_BLANK);
    ON_CALL(mock,Changed).WillByDefault([this](aecp_change k,uint16_t t,uint16_t i){aecp_nvm_changed(&owner,k,t,i);});
    aecp_open(&a);
    ASSERT_GT(nvm_rec_id_of(NVM_G_NAME,AECP_ENTITY_NAMES-1),255)<<"the shape has names past the first 256 ids";
    auto value=[](unsigned k){Bytes v(64,0);v[0]='n';v[1]=uint8_t('A'+k%26);v[2]=uint8_t('0'+k/26);return v;};
    for(unsigned k=0;k<AECP_ENTITY_NAMES;++k){
        auto body=target(names[k].type,names[k].index,72),name=value(k);put(body,4,names[k].name,2);
        std::copy(name.begin(),name.end(),body.begin()+8);ask(16,body);
    }
    unsigned delivered=0;while(aecp_nvm_poll(&owner))++delivered;
    EXPECT_EQ(delivered,AECP_ENTITY_NAMES)<<"every name's mark reaches the store, once";
    EXPECT_EQ(owner.pending_count,0u)<<"the pending count follows its bits";
    EXPECT_EQ(nvm_store_status()->n_dirty,AECP_ENTITY_NAMES)<<"the store holds every name dirty";
    EXPECT_TRUE(owner.released);
    save();
    a.open=false;ASSERT_TRUE(aecp_restore_defaults(&a));owner.released=false;nvm_fmodel_power_on();boot();
    ASSERT_EQ(nvm_store_status()->terminal,NVM_T_COMPLETE);
    for(unsigned k=0;k<AECP_ENTITY_NAMES;++k)
        EXPECT_EQ(latch(NVM_G_NAME,k,64),value(k))<<"name "<<k<<" (descriptor "<<names[k].type<<" "
                                                   <<names[k].index<<") survives the power cycle";
}

// #763: an emptied list in either direction and a non-default list in the other survive the store's power
// cycle (Milan v1.2 5.3.9.1, 5.3.10.1); the empty set is a framed record of UNUSED entries, never an erased one
TEST_F(Nvm, EmptyAndNonDefaultMapsSurviveTheRealStorePowerCycle)
{
    auto remove=[](const aecp_map &m,size_t from,size_t to){
        Bytes b=target(m.type,m.index,8+8*(to-from));put(b,4,to-from,2);
        for(size_t k=from;k<to;++k){auto &r=m.rows[k];size_t at=8+8*(k-from);
            put(b,at,r.stream,2);put(b,at+2,r.channel,2);put(b,at+4,r.cluster,2);put(b,at+6,r.cluster_channel,2);}
        return b;
    };
    for(unsigned type:{14u,15u}){
        SCOPED_TRACE(type);
        a.open=false;ASSERT_TRUE(aecp_restore_defaults(&a));
        nvm_fmodel_blank();nvm_fmodel_power_on();owner.released=false;boot();
        ASSERT_EQ(nvm_store_status()->terminal,NVM_T_BLANK);
        ON_CALL(mock,Changed).WillByDefault([this](aecp_change k,uint16_t t,uint16_t i){aecp_nvm_changed(&owner,k,t,i);});
        aecp_open(&a);
        aecp_map *e=nullptr,*o=nullptr;
        for(auto &m:pools) if(m.index==0) (m.type==type?e:o)=&m;
        ASSERT_TRUE(e&&o);ASSERT_GT(e->count,0u);ASSERT_GT(o->count,1u);
        ask(45,remove(*e,0,e->count));ask(45,remove(*o,o->count-1,o->count));
        ASSERT_EQ(e->count,0u);ASSERT_EQ(o->count,o->default_count-1u);
        unsigned empty=type==14?NVM_G_MAPI:NVM_G_MAPO,other=type==14?NVM_G_MAPO:NVM_G_MAPI;
        auto kept=latch(other,0,o->capacity*8);
        save();
        auto r=nvm_rec_of(empty,0);ASSERT_TRUE(r.ok);
        const uint8_t *rec=nvm_store_stage()+NVM_KLJ_HDR+r.off;
        EXPECT_EQ(get(rec,2),0x1722u)<<"the empty set is a framed record, not an erased one";
        EXPECT_TRUE(nvm_all_erased(rec+NVM_REC_HDR,r.plen))<<"every entry of the empty set is UNUSED";
        a.open=false;ASSERT_TRUE(aecp_restore_defaults(&a));ASSERT_EQ(e->count,e->default_count);
        owner.released=false;nvm_fmodel_power_on();boot();
        ASSERT_EQ(nvm_store_status()->terminal,NVM_T_COMPLETE);
        EXPECT_EQ(e->count,0u)<<"the empty list survives the power cycle";
        EXPECT_EQ(latch(other,0,kept.size()),kept)<<"the non-default list survives the power cycle";
        EXPECT_EQ(o->count,o->default_count-1u);
    }
}

TEST_F(Nvm, AbsentMapClipsButRefusedMapRevertsItsFormat)
{
    auto &m=pools[0];auto original=latch(NVM_G_MAPI,0,m.capacity*8);
    auto &d=desc(5);uint64_t format=get(d.defaults+74,8);
    Bytes narrow(8);put(narrow,0,(format&~(uint64_t(1023)<<22))|(uint64_t(4)<<22),8);
    ASSERT_EQ(owner.port.apply(&owner,NVM_G_FMTI,0,narrow.data(),8),NVM_APPLIED);
    ASSERT_EQ(owner.port.settle(&owner),NVM_APPLIED);
    EXPECT_EQ(m.count,4u);EXPECT_EQ(get(d.value+74,8),get(narrow,0,8));
    ASSERT_EQ(owner.port.rollback(&owner,NVM_W_D3),0);
    ASSERT_EQ(owner.port.apply(&owner,NVM_G_FMTI,0,narrow.data(),8),NVM_APPLIED);
    auto invalid=original;put(invalid,0,0xff00,2);
    ASSERT_EQ(owner.port.apply(&owner,NVM_G_MAPI,0,invalid.data(),invalid.size()),NVM_REFUSED);
    EXPECT_EQ(latch(NVM_G_MAPI,0,original.size()),original)<<"refusal does not partly replace the map";
    ASSERT_EQ(owner.port.settle(&owner),NVM_APPLIED);
    EXPECT_EQ(get(d.value+74,8),format)<<"a refused saved map keeps the full reset set";
    EXPECT_EQ(latch(NVM_G_MAPI,0,original.size()),original);
    Bytes out(8);EXPECT_FALSE(owner.port.latch(&owner,NVM_G_FMTI,0,out.data(),8));
}

TEST_F(Nvm, ScalarRecordsUseSharedValidationAndReserveUnknownGroups)
{
    for(auto [group,type,offset,width]:std::vector<std::array<unsigned,4>>{
        {NVM_G_CFG,0,310,2},{NVM_G_RATE,2,136,4},{NVM_G_CLKS,36,70,2},
        {NVM_G_FMTI,5,74,8},{NVM_G_FMTO,6,74,8}}){
        auto &d=desc(type);Bytes b(d.defaults+offset,d.defaults+offset+width);
        EXPECT_EQ(owner.port.apply(&owner,group,0,b.data(),width),NVM_APPLIED);
        EXPECT_EQ(latch(group,0,width),b);
        auto bad=Bytes(width,0xff);EXPECT_EQ(owner.port.apply(&owner,group,0,bad.data(),width),NVM_REFUSED);
        EXPECT_EQ(latch(group,0,width),b)<<"refused value preserves the accepted value";
    }
    Bytes b(64,0);
    for(auto [group,index]:std::vector<std::array<unsigned,2>>{
        {NVM_G_CFG,1},{NVM_G_NAME,AECP_ENTITY_NAMES},{NVM_G_SUID,0},{NVM_G_MCR,0},{255,0}}){
        EXPECT_EQ(owner.port.apply(&owner,group,index,b.data(),b.size()),NVM_REFUSED);
        EXPECT_FALSE(owner.port.latch(&owner,group,index,b.data(),b.size()));
    }
    a.open=true;EXPECT_EQ(owner.port.apply(&owner,NVM_G_CFG,0,b.data(),2),NVM_FAULT);
    EXPECT_EQ(owner.port.rollback(&owner,NVM_W_D3),-1);
    EXPECT_EQ(owner.port.rollback(&owner,NVM_W_BIND),0)<<"binding walk does not reset AECP values";
    EXPECT_EQ(owner.port.settle(&owner),NVM_FAULT);
    rekey([&]{model.count=0;});EXPECT_FALSE(owner.port.model_ready(&owner));
}

TEST_F(Nvm, MapRecordsRefuseMissingStorageAndNeverPartiallyLatch)
{
    auto &m=pools[1];auto original=latch(NVM_G_MAPO,0,m.capacity*8);
    EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPO,0,original.data(),original.size()),NVM_APPLIED);
    EXPECT_EQ(latch(NVM_G_MAPO,0,original.size()),original);
    auto b=original;EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPO,0,b.data(),b.size()-1),NVM_REFUSED);
    EXPECT_FALSE(owner.port.latch(&owner,NVM_G_MAPO,0,b.data(),b.size()-1));EXPECT_EQ(b,original);
    owner.scratch_count=0;EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPO,0,b.data(),b.size()),NVM_FAULT);
    owner.scratch_count=AECP_ENTITY_MAP_MAX;
    for(unsigned group:{NVM_G_MAPI,NVM_G_MAPO}){
        EXPECT_EQ(owner.port.apply(&owner,group,65535,b.data(),b.size()),NVM_FAULT);
        EXPECT_FALSE(owner.port.latch(&owner,group,65535,b.data(),b.size()));
    }
    m.configuration=1;EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPO,0,b.data(),b.size()),NVM_FAULT);
    m.configuration=0;a.open=true;
    EXPECT_EQ(owner.port.apply(&owner,NVM_G_MAPO,0,b.data(),b.size()),NVM_FAULT);
}

TEST_F(Nvm, EveryChangeQueuesOnlyItsOwnedRecords)
{
    boot();
    for(auto [kind,type,group]:std::vector<std::array<unsigned,3>>{
        {AECP_CHANGE_CONFIGURATION,0,NVM_G_CFG},{AECP_CHANGE_RATE,2,NVM_G_RATE},
        {AECP_CHANGE_CLOCK,36,NVM_G_CLKS},{AECP_CHANGE_FORMAT,5,NVM_G_FMTI},
        {AECP_CHANGE_FORMAT,6,NVM_G_FMTO},{AECP_CHANGE_LATENCY,6,NVM_G_PTOF},
        {AECP_CHANGE_MAP,14,NVM_G_MAPI},{AECP_CHANGE_MAP,15,NVM_G_MAPO}}){
        aecp_nvm_changed(&owner,aecp_change(kind),type,0);
        auto r=nvm_rec_of(group,0);ASSERT_TRUE(r.ok);
        for(unsigned n=0;n<AECP_NVM_WORDS;++n)EXPECT_EQ(owner.pending[n],n==r.id/32?(1u<<(r.id%32)):0u);
        EXPECT_EQ(owner.pending_count,1u);
        EXPECT_TRUE(aecp_nvm_poll(&owner));EXPECT_EQ(owner.pending_count,0u);EXPECT_FALSE(aecp_nvm_poll(&owner));
    }
    aecp_nvm_changed(&owner,AECP_CHANGE_NAME,5,1);
    unsigned expected=0;for(unsigned n=0;n<AECP_ENTITY_NAMES;++n){
        if(names[n].type==5&&names[n].index==1)++expected;
    }
    unsigned actual=0;while(aecp_nvm_poll(&owner))++actual;EXPECT_EQ(actual,expected);EXPECT_GT(actual,0u);
    aecp_nvm_changed(&owner,AECP_CHANGE_IDENTIFY,26,0);
    aecp_nvm_changed(&owner,AECP_CHANGE_SYSTEM_ID,0,0);
    aecp_nvm_changed(&owner,AECP_CHANGE_FORMAT,6,65535);
    // a name of a type the writable names' runs hold, at the index just past its last run, which
    // no run holds: past a run's count it marks no ordinal of the runs after it (#894)
    unsigned past=0;for(const auto&r:runs)if(r.type==5)past=std::max(past,unsigned(r.index+r.count));
    aecp_nvm_changed(&owner,AECP_CHANGE_NAME,5,uint16_t(past));
    EXPECT_FALSE(aecp_nvm_poll(&owner))<<"reserved and absent records never enter the queue";
}
#endif

#ifdef AECP_TEST_APP
namespace {
struct App : Nvm {
    mbx_model fabric{};
    ctrl_app application{};
    ctrl_app_aecp bridge{};
    aecp_mbx adapter{};
    acmp_nvm binding_owner{};
    adp_entity entity{ENTITY,1,MAC,0xc588,2,0x4801,2,0x4801,0};
    acmp_config connection{};
    ctrl_app_config setup{};
    alignas(std::max_align_t) uint8_t arena[SRP_POOL_ARENA_BYTES]{};
    srp_mbx reservation{};
    srp_source sources[MBX_N_IF][CTRL_SRP_SOURCES]{};
    acmp_env acmp_env_ports{};
    void SetUp() override {
        Nvm::SetUp();mbx_model_reset(&fabric);mbx_model_bind(&fabric,nullptr,nullptr);
        connection.entity_id=ENTITY;connection.n_interfaces=MBX_N_IF;connection.n_sinks=2;connection.n_sources=2;
        for(unsigned i=0;i<MBX_N_IF;++i){connection.mac[i]=MAC;cfg.mac[i]=MAC;}
        acmp_env_ports={nullptr,[](void*,uint64_t*p){*p=0;return false;},
            [](void*,unsigned,acmp_source_state*p){*p={};},[](void*,unsigned,const acmp_stream*){},
            [](void*,unsigned){},[](void*,unsigned){}};
        setup.entity=&entity;setup.arena=arena;setup.arena_bytes=sizeof arena;
        setup.classes=srp_pool_classes;setup.n_classes=SRP_POOL_N_CLASSES;
        setup.maap_allocation=[](void*,unsigned,uint64_t,uint16_t,bool){};
        setup.acmp=&connection;setup.acmp_env=&acmp_env_ports;
        connecting();
        ASSERT_TRUE(ctrl_app_compose(&application,&setup));
        composing();
        ASSERT_TRUE(ctrl_app_compose_aecp(&application,&bridge,&adapter,&cfg,&ports,&owner));
        aecp_nvm_init(&owner,&adapter.core,runs,AECP_ENTITY_NAME_RUNS,scratch,AECP_ENTITY_MAP_MAX);
        acmp_nvm_init(&binding_owner,&application.acmp.acmp,NVM_G_BIND,&owner.port);
        EXPECT_FALSE(ctrl_app_open_aecp(&bridge));
        nvm_store_boot(&nvm_fmodel_port,&binding_owner.port);
        ASSERT_TRUE(ctrl_app_open(&application,&setup));
        srp_mbx_config srp{};srp.link_rate_bps=1000000000;srp.licence=[](void*,unsigned,unsigned,bool){};
        for(unsigned i=0;i<MBX_N_IF;++i){srp.mac[i]=MAC;srp.sources[i]=sources[i];}
        ASSERT_TRUE(srp_mbx_init(&reservation,&srp));ASSERT_TRUE(ctrl_app_attach_srp(&application,&reservation));
        restored();
        ASSERT_TRUE(ctrl_app_open_aecp(&bridge));
    }
    //! Before the application's composition, with the streams' defaults set (#943).
    virtual void connecting() {}
    //! Before AECP's composition, and between the saved-state walk and AECP's open (#923).
    virtual void composing() {}
    virtual void restored() {}
    void TearDown() override { srp_mbx_destroy(&reservation);Nvm::TearDown(); }
    void service(unsigned count=20){for(unsigned i=0;i<count;++i)(void)ctrl_loop_service(&application.loop);}
    void aem(unsigned cmd,Bytes body={},uint64_t ctl=CTLR) {
        auto p=command(cmd,body,ctl);ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));service();
        mbx_model_advance_ms(&fabric,5);
    }
    void acmp(unsigned msg) {
        acmp_test::Pdu p{};p.msg=msg;p.controller=CTLR;p.listener=ENTITY;p.talker=0xabcdef0102030405;
        p.listener_uid=0;p.talker_uid=0;p.flags=8;p.seq=0x4567;
        auto bytes=acmp_test::acmpdu(p);ASSERT_TRUE(mbx_model_rx(&fabric,bytes.data(),bytes.size(),0));service();
    }
};
}

// IEEE 1722.1-2021 Table 7-2: the ENTITY descriptor's available_index is the
// one the most recently sent ENTITY_AVAILABLE carried, the ADPDU a controller
// compares it with (#665), not ADP's 6.2.2.15
// variable, which is already the next one's. 0 before the first; a link that
// goes down keeps it (Milan v1.2 5.6.3.5.6), and the disable's ENTITY_DEPARTING
// resets it to 0 (6.2.2.15).
TEST_F(App, EntityReadSeesTheLastAdvertisedIndex)
{
    for(unsigned interface=0;interface<MBX_N_IF;++interface){
        unsigned cursor=fabric.tx_sent,count=0;
        uint64_t last=0;
        auto collect=[&]{
            while(cursor<fabric.tx_sent){auto p=mbx_model_tx_frame(&fabric,cursor++);
                ASSERT_NE(p,nullptr)<<"inspect advertisements before the capture ring retires them";
                if(p->interface==interface&&p->bytes[14]==0xfa&&(p->bytes[15]&15)==0){
                    ++count;last=get(p->bytes+50,4);}
            }
        };
        auto read=[&]{
            auto request=command(4,Bytes(8),CTLR,0);uint64_t value=~0ull;
            EXPECT_TRUE(mbx_model_rx(&fabric,request.data(),request.size(),interface));service();
            while(cursor<fabric.tx_sent){auto p=mbx_model_tx_frame(&fabric,cursor++);
                if(p==nullptr)continue;
                if(p->interface==interface&&p->bytes[14]==0xfa&&(p->bytes[15]&15)==0)last=get(p->bytes+50,4);
                if(p->bytes[14]==0xfb){EXPECT_EQ(p->interface,interface);value=get(p->bytes+78,4);}
            }
            return value;
        };
        EXPECT_EQ(read(),0u)<<"ENTITY reads 0 before the first ENTITY_AVAILABLE";
        mbx_model_set_link(&fabric,interface,true);service(1);collect();
        for(unsigned tick=0;tick<40&&count<3+interface;++tick){
            mbx_model_advance_ms(&fabric,1000);
            for(unsigned pass=0;pass<20;++pass){service(1);collect();}
        }
        ASSERT_GE(count,3u+interface)<<"N real advertisements precede the read";
        ASSERT_EQ(last,count-1u)<<"the Nth ENTITY_AVAILABLE carries N-1 (IEEE 1722.1-2021 6.2.2.15)";
        EXPECT_EQ(read(),last)<<"ENTITY reads the last ENTITY_AVAILABLE's available_index";
        const uint64_t advertised=last;
        mbx_model_set_link(&fabric,interface,false);service();
        EXPECT_EQ(read(),advertised)<<"a link down keeps the last ENTITY_AVAILABLE's available_index";
        mbx_model_set_link(&fabric,interface,true);service();
        adp_mbx_set_enable(&application.adp,false);service();
        EXPECT_EQ(read(),0u)<<"ENTITY reads 0 after its ENTITY_DEPARTING";
        adp_mbx_set_enable(&application.adp,true);mbx_model_set_link(&fabric,interface,false);service();
    }
}

TEST_F(App, DeferredStartAndLockUseTheRealAcmpOwner)
{
    acmp(6);acmp_sink_view v{};ASSERT_TRUE(acmp_view(&application.acmp.acmp,0,&v));
    ASSERT_TRUE(v.bound);ASSERT_FALSE(v.started);
    aem(34,target(5,0));ASSERT_TRUE(acmp_view(&application.acmp.acmp,0,&v));EXPECT_TRUE(v.started);
    aem(34,target(5,0));ASSERT_TRUE(acmp_view(&application.acmp.acmp,0,&v));EXPECT_TRUE(v.started);
    aem(35,target(5,0));ASSERT_TRUE(acmp_view(&application.acmp.acmp,0,&v));EXPECT_FALSE(v.started);
    EXPECT_EQ(adapter.core.reentries,0u);EXPECT_EQ(application.acmp.acmp.reentries,0u);
    aem(1,Bytes(16),CTLR+1);unsigned before=fabric.tx_sent;acmp(8);
    ASSERT_TRUE(acmp_view(&application.acmp.acmp,0,&v));EXPECT_TRUE(v.bound)<<"AECP lock governs ACMP unbind";
    bool refused=false;for(unsigned i=before;i<fabric.tx_sent;++i){auto p=mbx_model_tx_frame(&fabric,i);
        if(p->bytes[14]==0xfc&&p->bytes[15]==9)refused=(get(p->bytes+16,2)>>11)==16;}
    EXPECT_TRUE(refused);
}

// #665 F-INT: the split datapath reads each sink's started level from the
// mailbox's publication block (Milan v1.2 5.3.8.7). START/STOP moves it through
// acmp_set_started, a loop pass before the response is committed, and the
// composed path keeps F5's service budget with that write in it.
TEST_F(App, StartAndStopPublishTheStartedLevelBeforeTheirResponse)
{
    struct Trace{uint64_t ns=0;std::vector<std::pair<uint32_t,uint64_t>> writes;} t;
    struct Unhook{~Unhook(){mbx_host_trace(nullptr,nullptr);}} unhook;
    const uint32_t entry=MBX_PUB_BASE+MBX_PUB_SINK_BASE;
    const uint32_t binding=entry+MBX_PUB_SINK_REG_BINDING;
    const uint32_t head=MBX_CH_BASE+MBX_CH_AECP*MBX_CH_STRIDE+MBX_CH_REG_TX_HEAD;
    acmp(6);mbx_model_pub v{};mbx_model_pub_view(&fabric,0,&v);ASSERT_TRUE(v.bound[0]&&!v.started[0]);
    mbx_host_trace([](void*p,bool write,uint32_t offset,uint32_t){auto &s=*static_cast<Trace*>(p);
        s.ns+=100;if(write)s.writes.emplace_back(offset,s.ns);},&t);
    for(bool start:{true,false}){
        t.writes.clear();
        const uint64_t origin=t.ns;
        uint64_t published=UINT64_MAX;
        uint64_t committed=UINT64_MAX;
        unsigned writes=0;
        aem(start?34:35,target(5,0));
        for(auto &[offset,at]:t.writes){
            if(offset>=entry&&offset<entry+MBX_PUB_SINK_STRIDE)++writes;
            if(offset==binding)published=std::min(published,at);
            if(offset==head)committed=std::min(committed,at);
        }
        mbx_model_pub_view(&fabric,0,&v);
        EXPECT_EQ(v.started[0],start)<<"the datapath's started level follows START/STOP";
        EXPECT_EQ(writes,1u)<<"a START/STOP is one write of the sink's BINDING";
        ASSERT_NE(committed,UINT64_MAX)<<"the START/STOP response is committed";
        EXPECT_LT(published,committed)<<"BINDING.STARTED is published before the response is committed";
        std::printf("H-AECP-APP if=%u path=%u elapsed_ns=%llu\n",MBX_N_IF,start?34u:35u,
                    (unsigned long long)(committed-origin+1000100));
        EXPECT_LE(committed-origin+1000100,aecp_service_limit_ns)
            <<"the composed path, its publication included, keeps the original event service budget";
    }
}

TEST_F(App, MediaUnlockedNoticeCannotPassAnOwedUnbindResponse)
{
    aem(36);acmp(6);service();
    mbx_model_tx_pause(&fabric,true);
    // Fill ACMP's ring, so the UNBIND response stays in the real core queue.
    Bytes filler(70);filler[14]=0xfc;
    while(mbx_tx_send(MBX_CH_ACMP,0,filler.data(),filler.size())==MBX_STATUS_OK){}
    unsigned before=fabric.tx_sent;acmp(8);
    ASSERT_TRUE(acmp_change_pending(&application.acmp.acmp,0));
    ctrl_app_aecp_changed(&bridge,5,0,8);service();
    EXPECT_EQ(adapter.core.cfg.events[&desc(5)-descriptors.data()].pending,0u);
    EXPECT_EQ(fabric.tx_sent,before);
    mbx_model_tx_pause(&fabric,false);service(100);
    unsigned response=UINT32_MAX,notice=UINT32_MAX;
    for(unsigned i=before;i<fabric.tx_sent;++i){auto p=mbx_model_tx_frame(&fabric,i);
        if(p->bytes[14]==0xfc&&p->bytes[15]==9)response=i;
        if(p->bytes[14]==0xfb&&get(p->bytes+36,2)==0x8029)notice=i;
    }
    ASSERT_NE(response,UINT32_MAX);ASSERT_NE(notice,UINT32_MAX);EXPECT_LT(response,notice);
    EXPECT_FALSE(acmp_change_pending(&application.acmp.acmp,0));
}

TEST_F(App, PhysicalObservationsAndAcceptedWritesRetainTheirOwner)
{
    for(auto [cmd,type]:std::vector<std::array<unsigned,2>>{{15,6},{39,9},{40,0},{41,36}}){
        unsigned before=fabric.tx_sent;aem(cmd,target(type,0));
        bool success=false;for(unsigned n=before;n<fabric.tx_sent;++n){auto p=mbx_model_tx_frame(&fabric,n);
            if(p->bytes[14]==0xfb&&get(p->bytes+36,2)==cmd)success=get(p->bytes+16,2)>>11==0;}
        EXPECT_TRUE(success)<<cmd;
    }
    auto format=target(5,0,12);put(format,4,get(desc(5).defaults+74,8),8);
    EXPECT_CALL(mock,Format(5,0,_)).Times(1);
    EXPECT_CALL(mock,Changed(AECP_CHANGE_FORMAT,5,0)).Times(1);
    aem(8,format);EXPECT_TRUE(nvm_store_status()->dirty);
    ctrl_app_aecp_changed(&bridge,6,0,8);service();
    ctrl_app_aecp_changed(&bridge,5,65535,8);service();
    observations=false;unsigned before=fabric.tx_sent;aem(15,target(5,0));
    bool refused=false;for(unsigned n=before;n<fabric.tx_sent;++n){auto p=mbx_model_tx_frame(&fabric,n);
        if(p->bytes[14]==0xfb)refused=(get(p->bytes+16,2)>>11)==10;}
    EXPECT_TRUE(refused)<<"an unavailable physical snapshot cannot report success";
}

TEST_F(App, InputInfoReflectsAcmpSettlementAndFailures)
{
    auto &sink=application.acmp.acmp.sinks[0];aecp_stream_info v{};
    auto read=[&]{return bridge.ports.stream(&bridge,0,5,0,&v);};
    ASSERT_TRUE(read());EXPECT_EQ(v.flags,0x80000000u);
    acmp(6);ASSERT_TRUE(read());EXPECT_TRUE(v.bound);EXPECT_FALSE(v.running);EXPECT_TRUE(v.flags&8u);
    sink.started=true;ASSERT_TRUE(read());EXPECT_TRUE(v.running);EXPECT_FALSE(v.flags&8u);
    sink.state=ACMP_SETTLED_RSV_OK;sink.tk_failed=false;
    ASSERT_TRUE(read());EXPECT_EQ(v.flags,0xf6000006u);EXPECT_EQ(v.flags_ex,1u);
    sink.tk_failed=true;ASSERT_TRUE(read());EXPECT_EQ(v.flags,0xfe000046u);
    EXPECT_FALSE(bridge.ports.stream(&bridge,0,5,ACMP_MAX_SINKS,&v));
    unsigned source_calls=0;
    unsigned srp_calls=0;
    acmp_env_ports.ctx=&source_calls;
    acmp_env_ports.source=[](void*p,unsigned i,acmp_source_state*v){++*static_cast<unsigned*>(p);v->stream.vlan_id=i;};
    acmp_source_state source{};bridge.acmp_ports.source(&bridge,7,&source);
    EXPECT_EQ(source_calls,1u);EXPECT_EQ(source.stream.vlan_id,7u);
    acmp_env_ports.ctx=&srp_calls;
    acmp_env_ports.srp=[](void*p,unsigned,const acmp_stream*){++*static_cast<unsigned*>(p);};
    bridge.acmp_ports.srp(&bridge,0,nullptr);EXPECT_EQ(srp_calls,1u);
}

// #1006 (Milan v1.2 5.4.2.10.1; IEEE 1722.1-2021 7.4.16.2): a STREAM_INPUT whose Talker is registered reports that
// registration's AccumulatedLatency as msrp_accumulated_latency, with MSRP_ACC_LAT_VALID: a Talker Advertise's, or a
// Talker Failed's with its failure code and bridge ID (MSRP_FAILURE_VALID). With none registered the face's answer
// stands.
TEST_F(App, InputInfoCarriesItsRegisteredTalkersLatencyAndFailure)
{
    auto &sink=application.acmp.acmp.sinks[0];aecp_stream_info v{};
    auto read=[&]{v=aecp_stream_info{};return bridge.ports.stream(&bridge,0,5,0,&v);};
    ASSERT_TRUE(read());
    const uint32_t face=v.latency;
    auto &k=reservation.ifs[connection.sink_interface[0]].sinks[0];
    k.advertise_latency=137445u;k.failed_latency=5000u;
    const uint8_t failure[SRP_FAILURE_BYTES]={0x80,0x00,0x02,0x03,0x04,0x05,0x06,0x07,4};
    std::copy(failure,failure+SRP_FAILURE_BYTES,k.failure_info);
    acmp(6);ASSERT_TRUE(read());
    EXPECT_EQ(v.flags&0x28000000u,0u)<<"no Talker registered: neither MSRP_ACC_LAT_VALID nor MSRP_FAILURE_VALID";
    EXPECT_EQ(v.latency,face)<<"no Talker registered: the face's latency stands";
    sink.state=ACMP_SETTLED_RSV_OK;sink.tk_failed=false;ASSERT_TRUE(read());
    EXPECT_EQ(v.flags&0x28000000u,0x20000000u)<<"a Talker Advertise registered: MSRP_ACC_LAT_VALID alone";
    EXPECT_EQ(v.latency,137445u)<<"a Talker Advertise registered: its accumulated latency";
    EXPECT_EQ(v.failure_code,0u)<<"a Talker Advertise registered: no failure code";
    EXPECT_EQ(v.failure_bridge_id,0u)<<"a Talker Advertise registered: no failure bridge ID";
    sink.tk_failed=true;ASSERT_TRUE(read());
    EXPECT_EQ(v.flags&0x28000000u,0x28000000u)<<"a Talker Failed registered: MSRP_ACC_LAT_VALID and MSRP_FAILURE_VALID";
    EXPECT_EQ(v.latency,5000u)<<"a Talker Failed registered: its accumulated latency";
    EXPECT_EQ(v.failure_code,4u)<<"a Talker Failed registered: its failure code";
    EXPECT_EQ(v.failure_bridge_id,0x8000020304050607ull)<<"a Talker Failed registered: its bridge ID";

    // At the first ACMP sink outside the SRP table, the stream port must keep the face's fields.
    static_assert(CTRL_SRP_SINKS <= ACMP_MAX_SINKS);
    if constexpr (CTRL_SRP_SINKS < ACMP_MAX_SINKS) {
        auto &acmp_core=application.acmp.acmp;
        acmp_core.cfg.n_sinks=CTRL_SRP_SINKS+1u;
        acmp_core.sinks[CTRL_SRP_SINKS]=sink;
        aecp_stream_info face_info{};
        ASSERT_TRUE(ports.stream(ports.ctx,0,5,CTRL_SRP_SINKS,&face_info));
        ASSERT_TRUE(bridge.ports.stream(&bridge,0,5,CTRL_SRP_SINKS,&v));
        EXPECT_EQ(v.latency,face_info.latency);
        EXPECT_EQ(v.failure_code,face_info.failure_code);
        EXPECT_EQ(v.failure_bridge_id,face_info.failure_bridge_id);
    }
}

TEST_F(App, CompositionRefusalsLeaveExistingBindingsIntact)
{
    const auto *existing=application.acmp.acmp.env;
    ctrl_app candidate{};ctrl_app_aecp next{};aecp_mbx next_mbx{};
    EXPECT_FALSE(ctrl_app_compose_aecp(&candidate,&next,&next_mbx,&cfg,&ports,&owner));
    candidate.loop.rx[MBX_CH_ACMP].fn=application.loop.rx[MBX_CH_ACMP].fn;
    candidate.loop.rx[MBX_CH_AECP].fn=application.loop.rx[MBX_CH_AECP].fn;
    EXPECT_FALSE(ctrl_app_compose_aecp(&candidate,&next,&next_mbx,&cfg,&ports,&owner));
    candidate.loop.rx[MBX_CH_AECP].fn=nullptr;candidate.loop.n_polls=CTRL_LOOP_MAX_POLLS-1;
    EXPECT_FALSE(ctrl_app_compose_aecp(&candidate,&next,&next_mbx,&cfg,&ports,&owner));
    candidate.loop.n_polls=0;auto invalid=cfg;invalid.interfaces=0;
    EXPECT_FALSE(ctrl_app_compose_aecp(&candidate,&next,&next_mbx,&invalid,&ports,&owner));
    candidate.loop.n_sinks=CTRL_LOOP_MAX_SINKS;
    EXPECT_FALSE(ctrl_app_compose_aecp(&candidate,&next,&next_mbx,&cfg,&ports,&owner));
    EXPECT_EQ(application.acmp.acmp.env,existing);
}

TEST_F(App, ExpiredAndMissingStartRequestsCannotApplyLate)
{
    auto &entry=application.loop.polls[application.loop.n_polls-2];
    // The SRP attachment follows composition; find the bridge's actual poll.
    auto deliver=entry;
    for(unsigned n=0;n<application.loop.n_polls;++n)
        if(application.loop.polls[n].ctx==&bridge)deliver=application.loop.polls[n];
    application.acmp.acmp.sinks[0].bound=true;
    bridge.ports.start(&bridge,0,true);adapter.core.start_pending=false;
    deliver.fn(deliver.ctx);EXPECT_FALSE(bridge.start_pending);
    EXPECT_FALSE(application.acmp.acmp.sinks[0].started);
    application.acmp.acmp.sinks[0].bound=false;
    for(unsigned index:{0u,ACMP_MAX_SINKS}){
        bridge.ports.start(&bridge,index,true);adapter.core.start_pending=true;
        deliver.fn(deliver.ctx);EXPECT_FALSE(adapter.core.start_pending);
        EXPECT_FALSE(application.acmp.acmp.sinks[0].started);
    }
    application.acmp.acmp.sinks[0].bound=true;application.acmp.acmp.in_port=true;
    bridge.ports.start(&bridge,0,true);adapter.core.start_pending=true;deliver.fn(deliver.ctx);
    application.acmp.acmp.in_port=false;
    EXPECT_EQ(get(adapter.core.response+16,2)>>11,10u);
    EXPECT_FALSE(application.acmp.acmp.sinks[0].started);
}

TEST_F(App, UnboundStartAndStopAreSuccessfulNoOps)
{
    aem(36);
    for(unsigned cmd:{34,35}){
        unsigned first=fabric.tx_sent;aem(cmd,target(5,0));
        unsigned responses=0,notices=0;
        for(unsigned n=first;n<fabric.tx_sent;++n){auto p=mbx_model_tx_frame(&fabric,n);
            if(p->bytes[14]!=0xfb)continue;
            if(get(p->bytes+36,2)&0x8000)++notices;
            else {++responses;EXPECT_EQ(get(p->bytes+16,2)>>11,0u);}
        }
        EXPECT_EQ(responses,1u);EXPECT_EQ(notices,0u);
        EXPECT_FALSE(application.acmp.acmp.sinks[0].started);
    }
    auto rx=application.loop.rx[MBX_CH_SRP];application.loop.rx[MBX_CH_SRP].fn=nullptr;
    EXPECT_TRUE(ctrl_app_open_aecp(&bridge));application.loop.rx[MBX_CH_SRP]=rx;
}

namespace {
//! Every STREAM_OUTPUT of the shape as the platform composes it (ctrl_plat.c): output n on interface n % MBX_N_IF, its
//! Talker's stream_id the entity's MAC and n, ACMP's source port reporting MAAP's address for it, BASE + n, the value
//! PROBE_TX_RESPONSE carries. ACMP holds one source past SRP's generated shape. The face answers as the split
//! datapath's does (#943): the output declaring while `declaring` says so, with stream_dest_mac 0 and flags_ex 0.
struct AppOutputs : App {
    static constexpr uint64_t BASE=0x91e0f0000100;
    static constexpr unsigned OUTPUTS=CTRL_AEM_STREAM_OUTPUTS;
    std::array<bool,CTRL_SRP_SOURCES+2u> declaring{};
    bool allocated=true;
    static uint64_t sid(unsigned n) { return MAC<<16|n; }
    void connecting() override {
        static_assert(OUTPUTS==CTRL_SRP_SOURCES,"SRP declares every STREAM_OUTPUT's Talker");
        connection.n_sources=CTRL_SRP_SOURCES+1u;
        // MAAP claims an address of every output, so each output's DA gate can open (#957)
        entity.talker_stream_sources=uint16_t(OUTPUTS);
        for(unsigned n=0;n<connection.n_sources;++n)connection.source_interface[n]=uint8_t(n%MBX_N_IF);
        for(unsigned i=0;i<MBX_N_IF;++i){
            for(unsigned n=0;n<CTRL_SRP_SOURCES;++n)put(sources[i][n].value.stream_id.bytes,sid(n),8);
            mbx_model_set_link(&fabric,i,true);
        }
        acmp_env_ports.ctx=this;
        acmp_env_ports.source=[](void*p,unsigned n,acmp_source_state*v){
            *v={static_cast<AppOutputs*>(p)->allocated,{sid(n),BASE+n,2},false};};
        ON_CALL(mock,Stream).WillByDefault([this](unsigned,uint16_t type,uint16_t index,aecp_stream_info*v){
            const bool on=type==6u&&index<declaring.size()&&declaring[index];
            *v={on?sid(index):0u,0u,0u,on?0xf2000000u:0xa0000000u,2000000u,0u,uint16_t(on?2u:0u),0,0,0,false,false,
                v->brief};
            return true;});
    }
    //! A peer's MSRP Listener vector for `stream` on `interface`: one value, `event` (1 JoinIn, 5 Lv) and its
    //! declaration (1 Asking Failed, 2 Ready, 3 Ready Failed; IEEE 802.1Q-2018 35.2.2.7.2, 35.2.2.7.4).
    void listener(unsigned interface,uint64_t stream,unsigned event,unsigned declaration) {
        Bytes f(60);put(f,0,0x0180c200000e,6);put(f,6,0x020304010203,6);put(f,12,0x22ea,2);
        f[15]=3;f[16]=8;f[18]=14;f[20]=1;put(f,21,stream,8);
        f[29]=uint8_t(event*36u);f[30]=uint8_t(declaration*64u);
        ASSERT_TRUE(mbx_model_rx(&fabric,f.data(),f.size(),interface));settle(20);
    }
    void settle(unsigned ms) { for(unsigned k=0;k<ms;++k){mbx_model_advance_ms(&fabric,1);service(1);} }
    struct Info { unsigned status=~0u;uint32_t flags=0;uint64_t dest=~0ull;uint32_t flags_ex=~0u; };
    //! STREAM_OUTPUT n's GET_STREAM_INFO response as the first controller reads it (Milan v1.2 Figure 5.1).
    Info info(unsigned n) {
        const unsigned before=fabric.tx_sent;aem(15,target(6,n));
        for(unsigned k=before;k<fabric.tx_sent;++k){auto p=mbx_model_tx_frame(&fabric,k);
            if(p!=nullptr&&p->bytes[14]==0xfb&&(p->bytes[15]&15)==1&&get(p->bytes+36,2)==15u&&
               get(p->bytes+38,2)==6u&&get(p->bytes+40,2)==n)
                return {unsigned(get(p->bytes+16,2)>>11),uint32_t(get(p->bytes+42,4)),get(p->bytes+66,6),
                        uint32_t(get(p->bytes+86,4))};
        }
        ADD_FAILURE()<<"STREAM_OUTPUT "<<n<<"'s GET_STREAM_INFO is answered";
        return {};
    }
};
}

// #943 (Milan v1.2 5.4.2.10.2, Tables 5.8, 5.11 and 5.12; IEEE 1722.1-2021 7.4.16): at every STREAM_OUTPUT, while
// the face reports it declaring, its GET_STREAM_INFO carries its Talker's MAAP address as stream_dest_mac and follows
// the Listener registered for its stream_id on its own interface: REGISTERING for Ready, Ready Failed and Asking
// Failed, REGISTERING_FAILED for Asking Failed alone, the face's flags otherwise (MSRP_FAILURE_VALID follows the
// Talker Failed its source declares, never a Listener: #1006); both clear when the Talker withdraws and when the Listener leaves, and neither
// another output nor a Listener on another interface shows them.
TEST_F(AppOutputs, OutputInfoCarriesItsTalkersAddressAndItsListenersRegistration)
{
    settle(200);
    //! every other output, each read while it declares, shows no Listener: n's is not its own
    auto quiet=[&](unsigned n,const char *step){
        for(unsigned m=0;m<OUTPUTS;++m){
            if(m==n)continue;
            declaring[m]=true;
            const Info o=info(m);
            declaring[m]=false;
            EXPECT_EQ(o.flags_ex,0u)<<"no other output shows its Listener: output "<<m<<", "<<step;
            EXPECT_EQ(o.flags&0x40u,0u)<<"no other output shows its Listener: output "<<m<<", "<<step;
        }
    };
    for(unsigned n=0;n<OUTPUTS;++n){
        const unsigned interface=connection.source_interface[n];
        const Info idle=info(n);
        EXPECT_EQ(idle.status,0u);
        EXPECT_EQ(idle.dest,0u)<<"an undeclared STREAM_OUTPUT's stream_dest_mac is 0, as the fabric answers: "<<n;
        declaring[n]=true;
        const Info declared=info(n);
        EXPECT_EQ(declared.flags,0xf2000000u)<<"the face's flags, and no REGISTERING_FAILED with no Listener: "<<n;
        EXPECT_EQ(declared.dest,BASE+n)<<"a declaring STREAM_OUTPUT's stream_dest_mac is its Talker's MAAP address: "<<n;
        EXPECT_EQ(declared.flags_ex,0u)<<"no REGISTERING with no Listener: "<<n;
        if(MBX_N_IF>1u){
            // its stream's Listener, Asking Failed, on the interface its Talker is not declared on, kept registered
            listener((interface+1u)%MBX_N_IF,sid(n),1u,1u);
            const Info other=info(n);
            EXPECT_EQ(other.flags_ex,0u)<<"another interface's Listener is not its own: output "<<n;
            EXPECT_EQ(other.flags,0xf2000000u)<<"another interface's Listener is not its own: output "<<n;
        }
        for(auto [declaration,failed]:{std::pair{2u,false},std::pair{3u,false},std::pair{1u,true}}){
            listener(interface,sid(n),1u,declaration);
            const Info r=info(n);
            EXPECT_EQ(r.flags_ex,1u)
                <<"REGISTERING while declaring and registering a matching Listener (Table 5.8): output "<<n
                <<", declaration "<<declaration;
            EXPECT_EQ(r.flags&~0x08000000u,failed?0xf2000040u:0xf2000000u)
                <<"REGISTERING_FAILED for a Listener Asking Failed alone (Table 5.11), in the face's flags: output "
                <<n<<", declaration "<<declaration;
            EXPECT_EQ((r.flags&0x08000000u)!=0u,reservation.ifs[interface].sources[n].failure_info[8]!=0u)
                <<"MSRP_FAILURE_VALID for the Talker Failed its source declares, never for a Listener: output "<<n
                <<", declaration "<<declaration;
            EXPECT_EQ(r.dest,BASE+n)<<"a declaring STREAM_OUTPUT's stream_dest_mac is its Talker's MAAP address: "<<n;
            quiet(n,"its Listener registered");
        }
        declaring[n]=false;
        const Info withdrawn=info(n);
        EXPECT_EQ(withdrawn.flags_ex,0u)<<"both clear once the Talker withdraws: "<<n;
        EXPECT_EQ(withdrawn.flags&0x40u,0u)<<"both clear once the Talker withdraws: "<<n;
        EXPECT_EQ(withdrawn.dest,0u)<<"an undeclared STREAM_OUTPUT's stream_dest_mac is 0, as the fabric answers: "<<n;
        declaring[n]=true;
        EXPECT_EQ(info(n).flags&0x40u,0x40u)<<"REGISTERING_FAILED again as the Talker declares again: "<<n;
        listener(interface,sid(n),5u,1u);
        settle(1100);
        const Info left=info(n);
        EXPECT_EQ(left.flags_ex,0u)<<"both clear once the Listener leaves: "<<n;
        EXPECT_EQ(left.flags&0x40u,0u)<<"both clear once the Listener leaves: "<<n;
        EXPECT_EQ(left.dest,BASE+n)<<"a declaring STREAM_OUTPUT's stream_dest_mac is its Talker's MAAP address: "<<n;
        declaring[n]=false;
    }
    declaring[0]=true;
    listener(connection.source_interface[0],sid(0),1u,1u);
    allocated=false;
    EXPECT_EQ(info(0).dest,0u)<<"no address MAAP does not hold";
    allocated=true;
    aecp_stream_info v{};
    srp_mbx *srp=application.srp;application.srp=nullptr;
    const bool answered=bridge.ports.stream(&bridge,0,6,0,&v);
    application.srp=srp;
    ASSERT_TRUE(answered)<<"without SRP, an output is still answered";
    EXPECT_EQ(v.dest_mac,BASE)<<"without SRP, an output's address is still its Talker's";
    EXPECT_EQ(v.flags_ex|(v.flags&0x40u),0u)<<"without SRP, no Listener is registered";
    aecp_stream_info brief{};brief.brief=true;
    ASSERT_TRUE(bridge.ports.stream(&bridge,0,6,0,&brief));
    EXPECT_EQ(brief.dest_mac|brief.flags_ex|(brief.flags&0x40u),0u)
        <<"a brief observation of an output, a running check's, is the face's: bound and running alone";
    declaring[CTRL_SRP_SOURCES]=true;
    ASSERT_TRUE(bridge.ports.stream(&bridge,0,6,CTRL_SRP_SOURCES,&v))<<"a source past SRP's shape is answered";
    EXPECT_EQ(v.dest_mac,BASE+CTRL_SRP_SOURCES)<<"a source past SRP's shape has its Talker's address";
    EXPECT_EQ(v.flags_ex|(v.flags&0x40u),0u)<<"a source past SRP's shape registers no Listener";
    declaring[connection.n_sources]=true;
    EXPECT_FALSE(bridge.ports.stream(&bridge,0,6,uint16_t(connection.n_sources),&v))
        <<"an output ACMP holds no source for is not answered";
}

// Milan v1.2 5.4.2.10.2 (IEEE 1722.1-2021 7.4.16.2): while SRP declares a Talker Failed for a STREAM_OUTPUT's source,
// its GET_STREAM_INFO carries that declaration's failure code and bridge ID with MSRP_FAILURE_VALID; a Talker
// Advertise, which SRP records with no failure (srp_source.failure_info zero), carries neither.
TEST_F(AppOutputs, OutputInfoCarriesTheTalkerFailedItsSourceDeclares)
{
    settle(200);
    declaring[0]=true;
    aecp_stream_info v{};
    auto read=[&]{v=aecp_stream_info{};v.brief=false;return bridge.ports.stream(&bridge,0,6,0,&v);};
    ASSERT_TRUE(read());
    EXPECT_EQ(v.flags&0x08000000u,0u)<<"a source declaring a Talker Advertise: no MSRP_FAILURE_VALID";
    auto &s=reservation.ifs[connection.source_interface[0]].sources[0];
    const uint8_t failure[SRP_FAILURE_BYTES]={0x00,0x00,0x02,0x03,0x04,0x05,0x06,0x07,1};
    std::copy(failure,failure+SRP_FAILURE_BYTES,s.failure_info);
    ASSERT_TRUE(read());
    EXPECT_EQ(v.flags&0x08000000u,0x08000000u)<<"a source declaring a Talker Failed: MSRP_FAILURE_VALID";
    EXPECT_EQ(v.failure_code,1u)<<"a source declaring a Talker Failed: its failure code";
    EXPECT_EQ(v.failure_bridge_id,0x0000020304050607ull)<<"a source declaring a Talker Failed: its bridge ID";
    std::fill(s.failure_info,s.failure_info+SRP_FAILURE_BYTES,uint8_t{0});
    ASSERT_TRUE(read());
    EXPECT_EQ(v.flags&0x08000000u,0u)<<"a source whose Talker Failed is withdrawn: no MSRP_FAILURE_VALID";
}

// #957 (Milan v1.2 5.4.5.2, Table 5.22: a Stream Output's MSRP Listener attribute registration state; IEEE 1722.1-2021
// 7.5.2): at every STREAM_OUTPUT, while its DA gate is open, each change of the Listener registered for its
// stream_id on its own interface, a Listener Ready, Ready Failed or Asking Failed appearing, replacing another or going,
// is one unsolicited GET_STREAM_INFO response of that output to every registered controller, carrying the new flags
// (#943's REGISTERING and REGISTERING_FAILED). A Listener declared again unchanged, one on another interface and a pass
// with no change notify nothing, and no other output is notified. Each output's DA gate, what the face reports as its
// declaring, is held open, so its Talker declaration stays as it is across its Listener's changes: MAAP claims an
// address of every output and a PROBE_TX_COMMAND every output's turn holds each gate's 15 s window (Milan v1.2
// 4.3.3.1), so the Listener alone changes what an output shows.
TEST_F(AppOutputs, ListenerRegistrationChangeIsItsStreamOutputsNotice)
{
    aem(36);aem(36,{},CTLR+1);
    unsigned cursor=fabric.tx_sent;
    //! Each output's GET_STREAM_INFO notices to each controller since the last call, and the last one's flags.
    struct Seen { unsigned count[2]{};uint32_t flags=0;uint32_t flags_ex=~0u; };
    auto take=[&]{
        std::vector<Seen> seen(OUTPUTS);
        for(;cursor<fabric.tx_sent;++cursor){auto p=mbx_model_tx_frame(&fabric,cursor);
            EXPECT_NE(p,nullptr)<<"each step's frames are read before the capture drops them";
            if(p==nullptr||p->bytes[14]!=0xfb||get(p->bytes+36,2)!=0x800fu||get(p->bytes+38,2)!=6u)continue;
            const unsigned n=unsigned(get(p->bytes+40,2));
            const uint64_t controller=get(p->bytes+26,8);
            if(n>=OUTPUTS||(controller!=CTLR&&controller!=CTLR+1))continue;
            ++seen[n].count[controller==CTLR?0:1];
            seen[n].flags=uint32_t(get(p->bytes+42,4));seen[n].flags_ex=uint32_t(get(p->bytes+86,4));
        }
        return seen;
    };
    //! One notice of output n to each controller with `ex` and `failed`, and none of any other output.
    auto once=[&](unsigned n,uint32_t ex,bool failed,const char *step){
        const auto seen=take();
        for(unsigned m=0;m<OUTPUTS;++m){
            for(unsigned c=0;c<2u;++c){
                EXPECT_EQ(seen[m].count[c],m==n?1u:0u)
                    <<(m==n?"a Listener registration change is one notice of its STREAM_OUTPUT to every registered "
                            "controller":"no other STREAM_OUTPUT is notified")<<": output "<<n<<", "<<step
                    <<", output "<<m<<", controller "<<c;
            }
        }
        EXPECT_EQ(seen[n].flags_ex,ex)<<"the notice carries the new REGISTERING: output "<<n<<", "<<step;
        EXPECT_EQ(seen[n].flags&0x40u,failed?0x40u:0u)<<"the notice carries the new REGISTERING_FAILED: output "<<n
                                                      <<", "<<step;
    };
    //! No notice of any output.
    auto none=[&](const char *words,unsigned n,const char *step){
        const auto seen=take();
        for(unsigned m=0;m<OUTPUTS;++m)
            EXPECT_EQ(seen[m].count[0]+seen[m].count[1],0u)<<words<<": output "<<n<<", "<<step<<", output "<<m;
    };
    //! A PROBE_TX_COMMAND of every output on its own interface (IEEE 1722.1-2021 8.2.1), so each DA gate is open.
    auto probe=[&]{
        for(unsigned m=0;m<OUTPUTS;++m){
            acmp_test::Pdu p{};p.msg=0;p.controller=CTLR;p.talker=ENTITY;p.listener=0x0303cafef00d0001;
            p.talker_uid=uint16_t(m);p.seq=uint16_t(0x700+m);
            auto bytes=acmp_test::acmpdu(p);
            ASSERT_TRUE(mbx_model_rx(&fabric,bytes.data(),bytes.size(),connection.source_interface[m]));settle(2);
            take();
        }
    };
    for(unsigned k=0;k<100u;++k){
        bool held=true;
        for(unsigned i=0;i<MBX_N_IF;++i)held=held&&application.maap.ifs[i].core.valid;
        if(held)break;
        settle(100);take();
    }
    probe();settle(400);take();
    for(unsigned n=0;n<OUTPUTS;++n){
        ASSERT_NE(reservation.ifs[connection.source_interface[n]].gate>>n&1u,0u)<<"every output's DA gate is open: "<<n;
    }
    for(unsigned n=0;n<OUTPUTS;++n){
        const unsigned interface=connection.source_interface[n];
        probe();
        const uint32_t talker=reservation.ifs[interface].talkers>>n&1u;
        declaring[n]=true;
        listener(interface,sid(n),1u,2u);
        once(n,1u,false,"Ready appears");
        listener(interface,sid(n),1u,2u);
        none("a Listener declared again unchanged notifies nothing",n,"Ready again");
        listener(interface,sid(n),0u,2u);
        none("a Listener declared New again unchanged notifies nothing",n,"Ready's New again");
        listener(interface,sid(n),1u,3u);
        once(n,1u,false,"Ready Failed replaces Ready");
        listener(interface,sid(n),1u,1u);
        once(n,1u,true,"Asking Failed replaces Ready Failed");
        listener(interface,sid(n),1u,2u);
        once(n,1u,false,"Ready replaces Asking Failed");
        settle(1000);
        none("a pass with no change notifies nothing",n,"its Listener kept");
        listener(interface,sid(n),5u,2u);
        settle(1100);
        once(n,0u,false,"its Listener goes");
        if(MBX_N_IF>1u){
            listener((interface+1u)%MBX_N_IF,sid(n),1u,1u);
            none("a Listener on another interface notifies nothing",n,"Asking Failed on the other interface");
            listener((interface+1u)%MBX_N_IF,sid(n),5u,1u);
            settle(1100);
            none("a Listener on another interface notifies nothing",n,"its leave on the other interface");
        }
        EXPECT_EQ(reservation.ifs[interface].talkers>>n&1u,talker)
            <<"its Talker's declaration stays as it is across its Listener's changes: output "<<n;
        declaring[n]=false;
    }
}

// #957 across a link reset of an output's interface (Milan v1.2 5.4.5.2, Table 5.22; IEEE 1722.1-2021 7.5.2): the reset
// destroys the interface's SRP participants and the Listener registrations they hold, so once MAAP holds the output's
// address again and its Talker is declared again its answer shows no Listener, and the Listener's return, the bridge
// declaring it again once it registers that Talker, is one unsolicited GET_STREAM_INFO response of the output to every
// registered controller with the new flags, whatever the Listener declares (Asking Failed, Ready or Ready Failed) and
// whatever it declared before the reset, the same included; declared again unchanged it notifies nothing, and no other
// output is notified. The link's edges come apart and coalesced into one service. Where an output is on another
// interface, its Listener, which the reset kept and the bridge keeps declaring, notifies nothing. The reset holds the
// output's new MAAP address the hold-off (#956), longer than a registration's monitor (Milan v1.2 5.4.5.1), so each
// controller registers again before the Listener returns.
TEST_F(AppOutputs, ListenerRegistrationAfterALinkResetIsItsStreamOutputsNotice)
{
    aem(36);aem(36,{},CTLR+1);
    unsigned cursor=fabric.tx_sent;
    const unsigned n=0,interface=connection.source_interface[n];
    // an output on another interface, OUTPUTS if there is none
    unsigned other=OUTPUTS;
    for(unsigned m=OUTPUTS;m-->0u;)other=connection.source_interface[m]!=interface?m:other;
    //! Each output's GET_STREAM_INFO notices to each controller since the last call, and the last one's flags.
    struct Seen { unsigned count[2]{};uint32_t flags=0;uint32_t flags_ex=~0u; };
    auto take=[&]{
        std::vector<Seen> seen(OUTPUTS);
        for(;cursor<fabric.tx_sent;++cursor){auto p=mbx_model_tx_frame(&fabric,cursor);
            EXPECT_NE(p,nullptr)<<"each step's frames are read before the capture drops them";
            if(p==nullptr||p->bytes[14]!=0xfb||get(p->bytes+36,2)!=0x800fu||get(p->bytes+38,2)!=6u)continue;
            const unsigned n=unsigned(get(p->bytes+40,2));
            const uint64_t controller=get(p->bytes+26,8);
            if(n>=OUTPUTS||(controller!=CTLR&&controller!=CTLR+1))continue;
            ++seen[n].count[controller==CTLR?0:1];
            seen[n].flags=uint32_t(get(p->bytes+42,4));seen[n].flags_ex=uint32_t(get(p->bytes+86,4));
        }
        return seen;
    };
    //! A PROBE_TX_COMMAND of every output on its own interface (IEEE 1722.1-2021 8.2.1), so each DA gate is open.
    auto probe=[&]{
        for(unsigned m=0;m<OUTPUTS;++m){
            acmp_test::Pdu p{};p.msg=0;p.controller=CTLR;p.talker=ENTITY;p.listener=0x0303cafef00d0001;
            p.talker_uid=uint16_t(m);p.seq=uint16_t(0x700+m);
            auto bytes=acmp_test::acmpdu(p);
            ASSERT_TRUE(mbx_model_rx(&fabric,bytes.data(),bytes.size(),connection.source_interface[m]));settle(2);
            take();
        }
    };
    //! Every interface's MAAP holds its range (an announce after its probes, IEEE 1722-2016 B.3).
    auto valid=[&]{
        for(unsigned k=0;k<200u;++k){
            bool held=true;
            for(unsigned i=0;i<MBX_N_IF;++i)held=held&&application.maap.ifs[i].core.valid;
            if(held)return true;
            settle(100);take();
            if(other<OUTPUTS)listener(connection.source_interface[other],sid(other),1u,2u);
        }
        return false;
    };
    auto gate=[&](unsigned m){return (reservation.ifs[connection.source_interface[m]].gate>>m&1u)!=0u;};
    auto declared=[&]{return (reservation.ifs[interface].talkers>>n&1u)!=0u;};
    ASSERT_TRUE(valid())<<"(MAAP holds every interface's range)";
    probe();settle(400);take();
    ASSERT_TRUE(gate(n)&&declared())<<"(output 0's DA gate is open and its Talker declared)";
    for(unsigned declaration=1u;declaration<=3u;++declaration){
        for(unsigned coalesced=0u;coalesced<2u;++coalesced){
            const std::string step=std::string(declaration==1u?"Asking Failed":declaration==2u?"Ready":"Ready Failed")+
                                   (coalesced!=0u?", the link's edges coalesced":", the link's edges apart");
            declaring[n]=true;
            listener(interface,sid(n),1u,declaration);
            if(other<OUTPUTS){
                declaring[other]=true;
                listener(connection.source_interface[other],sid(other),1u,2u);
            }
            take();
            ASSERT_EQ(info(n).flags_ex,1u)<<"(its Listener registers): "<<step;
            mbx_model_set_link(&fabric,interface,false);
            if(coalesced==0u){
                settle(50);
                declaring[n]=gate(n);
            }
            mbx_model_set_link(&fabric,interface,true);settle(50);
            ASSERT_TRUE(valid())<<"(MAAP holds the range again): "<<step;
            for(unsigned k=0;k<450u&&!(gate(n)&&declared());++k){
                probe();settle(100);
                if(other<OUTPUTS)listener(connection.source_interface[other],sid(other),1u,2u);
            }
            ASSERT_TRUE(gate(n)&&declared())<<"(output 0's Talker is declared again): "<<step;
            declaring[n]=true;
            aem(36);aem(36,{},CTLR+1);
            probe();settle(400);take();
            EXPECT_EQ(info(n).flags_ex,0u)<<"the answer shows no Listener once a reset destroyed its registration: "<<step;
            listener(interface,sid(n),1u,declaration);
            const auto seen=take();
            for(unsigned m=0;m<OUTPUTS;++m){
                for(unsigned c=0;c<2u;++c){
                    EXPECT_EQ(seen[m].count[c],m==n?1u:0u)
                        <<(m==n?"a Listener's return after a link reset is one notice of its STREAM_OUTPUT to every "
                                "registered controller":"no other STREAM_OUTPUT is notified")
                        <<": "<<step<<", output "<<m<<", controller "<<c;
                }
            }
            EXPECT_EQ(seen[n].flags_ex,1u)<<"the notice carries the new REGISTERING: "<<step;
            EXPECT_EQ(seen[n].flags&0x40u,declaration==1u?0x40u:0u)<<"the notice carries the new REGISTERING_FAILED: "
                                                                    <<step;
            listener(interface,sid(n),1u,declaration);
            if(other<OUTPUTS){
                listener(connection.source_interface[other],sid(other),1u,2u);
            }
            const auto again=take();
            for(unsigned m=0;m<OUTPUTS;++m){
                EXPECT_EQ(again[m].count[0]+again[m].count[1],0u)
                    <<"a Listener declared again unchanged, or kept on another interface, notifies nothing: "<<step
                    <<", output "<<m;
            }
        }
    }
    declaring[n]=false;
    if(other<OUTPUTS)declaring[other]=false;
}

// Milan v1.2 5.5.4.3, Table 5.47 (#954): a talker's GET_TX_STATE_RESPONSE carries REGISTERING_FAILED while the Listener
// SRP registers for its stream on its interface asks failed, by the one rule its STREAM_OUTPUT's GET_STREAM_INFO
// REGISTERING_FAILED follows (Table 5.11). The SRP composition states it over the platform's source port, which here
// reports no Listener of its own, so a platform need not repeat it: Asking Failed alone sets it, Ready and Ready Failed
// clear it, and it drops once the registration goes.
TEST_F(AppOutputs, GetTxStateCarriesTheAskingFailedItsStreamInfoShows)
{
    settle(200);
    uint16_t seq=0x7300;
    //! GET_TX_STATE of talker n from a controller: its response's REGISTERING_FAILED, or ~0u when none is sent
    auto tx_state=[&](unsigned n){
        acmp_test::Pdu c{};c.msg=4;c.controller=CTLR;c.talker=ENTITY;c.talker_uid=uint16_t(n);
        c.listener=0x0303cafef00d0001;c.seq=++seq;
        const auto frame=acmp_test::acmpdu(c);
        const unsigned before=fabric.tx_sent;
        settle(MBX_CH_ACMP_RATE_REFILL_MS);
        EXPECT_TRUE(mbx_model_rx(&fabric,frame.data(),frame.size(),connection.source_interface[n]));settle(4);
        for(unsigned k=before;k<fabric.tx_sent;++k){auto p=mbx_model_tx_frame(&fabric,k);
            if(p!=nullptr&&p->len>=68u&&p->bytes[14]==0xfc&&(p->bytes[15]&15)==5&&get(p->bytes+62,2)==seq)
                return unsigned(acmp_test::read(p->bytes).flags&0x40u);
        }
        return ~0u;
    };
    for(unsigned n=0;n<OUTPUTS;++n){
        const unsigned interface=connection.source_interface[n];
        declaring[n]=true;
        EXPECT_EQ(tx_state(n),0u)<<"no REGISTERING_FAILED with no Listener registered: output "<<n;
        for(auto [declaration,failed]:{std::pair{1u,true},std::pair{2u,false},std::pair{3u,false},std::pair{1u,true}}){
            listener(interface,sid(n),1u,declaration);
            EXPECT_EQ(tx_state(n),failed?0x40u:0u)
                <<"GET_TX_STATE REGISTERING_FAILED for a Listener Asking Failed alone (Table 5.47): output "<<n
                <<", declaration "<<declaration;
            EXPECT_EQ(info(n).flags&0x40u,failed?0x40u:0u)
                <<"GET_STREAM_INFO REGISTERING_FAILED by the same rule (Table 5.11): output "<<n
                <<", declaration "<<declaration;
        }
        listener(interface,sid(n),5u,1u);
        settle(1100);
        EXPECT_EQ(tx_state(n),0u)<<"REGISTERING_FAILED drops once the Listener's registration goes: output "<<n;
        declaring[n]=false;
    }
}

namespace {
//! The composition with the integrator's map store (#923), a saved input map restored by the walk.
struct AppStore : App {
    std::vector<std::tuple<bool,unsigned,std::vector<aecp_mapping>>> edits;
    aecp_mapping saved{0,2,0,0};
    void composing() override {
        store();
        ON_CALL(mock,Edit).WillByDefault([this](bool remove,uint16_t type,uint16_t,std::vector<aecp_mapping> rows){
            EXPECT_FALSE(adapter.core.open)<<"the restored maps reach the store before AECP opens";
            edits.emplace_back(remove,type,rows);return 0u;});
    }
    void restored() override {
        ASSERT_TRUE(owner.released)<<"the walk ended";
        ASSERT_EQ(aecp_map_restore(&adapter.core,&pools[0],&saved,1),0u);
    }
};
}

// #923: AECP's open commits the restored maps to the integrator's store before AECP opens: the input port's reset set
// removed, its saved set added (ctrl_app_open_aecp)
TEST_F(AppStore, TheRestoredMapsReachTheStoreBeforeAecpOpens)
{
    ASSERT_EQ(pools[0].type,14u);ASSERT_GT(pools[0].default_count,0u);
    std::vector<aecp_mapping> reset(pools[0].defaults,pools[0].defaults+pools[0].default_count);
    using Edit=std::tuple<bool,unsigned,std::vector<aecp_mapping>>;
    ASSERT_EQ(edits.size(),2u)<<"AECP's open commits the restored maps";
    EXPECT_EQ(edits[0],Edit(true,14,reset))<<"the reset set the store holds removed";
    EXPECT_EQ(edits[1],Edit(false,14,{saved}))<<"the saved set added";
    EXPECT_TRUE(adapter.core.open);EXPECT_TRUE(same_rows(pools[0],{saved}));
}

// #936: SRP's record of a source whose Talker declaration changed is its STREAM_OUTPUT's GET_STREAM_INFO notice
// (Milan v1.2 5.4.5.2, Table 5.22; IEEE 1722.1-2021 7.5.2): the SRP delivery takes it and the bridge raises the
// notice of that STREAM_OUTPUT, which every registered controller is sent once (Milan v1.2 5.4.5.1). A source the
// record does not name, and a pass with no record, are notified nothing.
TEST_F(App, SrpDeclarationChangeIsItsStreamOutputsNotice)
{
    aem(36);aem(36,{},CTLR+1);service();
    const unsigned last=connection.n_sources-1u;
    auto notices=[&](unsigned from,unsigned index,uint64_t controller){
        unsigned n=0;
        for(unsigned k=from;k<fabric.tx_sent;++k){auto p=mbx_model_tx_frame(&fabric,k);
            if(p!=nullptr&&p->bytes[14]==0xfb&&get(p->bytes+36,2)==0x800fu&&get(p->bytes+38,2)==6u&&
               get(p->bytes+40,2)==index&&get(p->bytes+26,8)==controller)++n;}
        return n;
    };
    unsigned before=fabric.tx_sent;
    reservation.ifs[0].noticed=1u;service();
    EXPECT_EQ(reservation.ifs[0].noticed,0u)<<"the SRP delivery takes SRP's record";
    EXPECT_EQ(application.srp_noticed,0u)<<"the bridge raises every STREAM_OUTPUT the delivery took";
    for(uint64_t controller:{CTLR,CTLR+1}){
        EXPECT_EQ(notices(before,0,controller),1u)
            <<"a declaration changed notifies its STREAM_OUTPUT's GET_STREAM_INFO to every registered controller";
        EXPECT_EQ(notices(before,last,controller),0u)<<"a source the record does not name is notified nothing";
    }
    before=fabric.tx_sent;service();mbx_model_advance_ms(&fabric,50);service();
    EXPECT_EQ(notices(before,0,CTLR)+notices(before,last,CTLR),0u)<<"a pass with no record notifies nothing";
    before=fabric.tx_sent;
    reservation.ifs[MBX_N_IF-1u].noticed=1u<<last;service();
    for(uint64_t controller:{CTLR,CTLR+1}){
        EXPECT_EQ(notices(before,last,controller),1u)
            <<"a declaration changed notifies its STREAM_OUTPUT's GET_STREAM_INFO to every registered controller";
        EXPECT_EQ(notices(before,0,controller),0u)<<"a source the record does not name is notified nothing";
    }
}

// #936 (ctrl_loop.h, the polls: only a pass that handled nothing and owes nothing sleeps in mbx_hal_wait()): from the
// pass that takes SRP's record to its STREAM_OUTPUT's notice committed to every registered controller, no pass
// reports the loop idle. Each pass is stepped alone, from an idle loop, until one returns 0.
TEST_F(App, NoPassIsIdleWhileAStreamOutputsNoticeIsOwed)
{
    aem(36);aem(36,{},CTLR+1);
    const unsigned last=connection.n_sources-1u;
    auto notices=[&](unsigned from,unsigned index,uint64_t controller){
        unsigned n=0;
        for(unsigned k=from;k<fabric.tx_sent;++k){auto p=mbx_model_tx_frame(&fabric,k);
            if(p!=nullptr&&p->bytes[14]==0xfb&&get(p->bytes+36,2)==0x800fu&&get(p->bytes+38,2)==6u&&
               get(p->bytes+40,2)==index&&get(p->bytes+26,8)==controller)++n;}
        return n;
    };
    auto idle=[&]{for(unsigned k=0;k<256u;++k)if(ctrl_loop_service(&application.loop)==0u)return k;return 256u;};
    ASSERT_LT(idle(),256u)<<"the loop reaches an idle pass";
    for(auto [interface,source]:{std::pair{0u,0u},std::pair{MBX_N_IF-1u,last}}){
        const unsigned before=fabric.tx_sent;
        reservation.ifs[interface].noticed=1u<<source;
        ASSERT_LT(idle(),256u)<<"the loop reaches an idle pass";
        for(uint64_t controller:{CTLR,CTLR+1}){
            EXPECT_EQ(notices(before,source,controller),1u)
                <<"no pass is idle while a STREAM_OUTPUT's notice is owed";
        }
    }
}
#endif

namespace {
// The owed-notice queue (#894, the ruling of 2026-11-12 on aecp_ready): slots given, so AECP takes its next record
// while a command's notice is owed, under its conditions (a) to (d).
struct Queued : Core {
    std::array<aecp_owed,2> slots{};
    void SetUp() override {
        Core::SetUp();
        cfg.owed=slots.data();cfg.owed_slots=slots.size();cfg.queue=&aecp_owed_queue;
        ASSERT_TRUE(aecp_init(&a,&cfg,&ports));aecp_open(&a);
    }
    // A SET_NAME of the entity's name by `controller`, its bytes `fill`, taken in a record's turn with no poll after it.
    void set_name(uint64_t controller,uint8_t fill) {
        Bytes name=target(0,0,72);std::fill(name.begin()+8,name.end(),fill);
        auto b=command(16,name,controller);aecp_rx(&a,0,b.data(),b.size());
    }
    static bool notice(const Bytes& f) { return (get(f,36,2)&0x8000u)!=0u; }
};
// The queue at the AECP channel's burst of 16, the depth an integrator gives AECP at one interface
// (AECP_MBX_OWED_SLOTS).
struct QueuedBurst : Queued {
    std::array<aecp_owed,16> burst{};
    void SetUp() override {
        Queued::SetUp();
        cfg.owed=burst.data();cfg.owed_slots=burst.size();
        ASSERT_TRUE(aecp_init(&a,&cfg,&ports));aecp_open(&a);
    }
};
// An ADD_AUDIO_MAPPINGS' or REMOVE_AUDIO_MAPPINGS' body: STREAM_PORT_INPUT 0 and `count` copies of one mapping, its
// response as long, 38 + 8 + 8 x count octets.
Bytes mappings(unsigned count) {
    Bytes rows=target(14,0,8+count*8);put(rows,4,count,2);
    for(size_t at=8;at<rows.size();at+=8){put(rows,at,0,2);put(rows,at+2,1,2);put(rows,at+4,1,2);put(rows,at+6,0,2);}
    return rows;
}
}

// (a), (b), (d): two controllers' back-to-back SET_NAMEs, the second taken while the first's notice is owed. Each
// response is committed in its record's turn and precedes its own notices; every recipient has the notices in the order
// their commands were taken, one each, its sequence_id one on per notice; no requester has its own (Milan v1.2 5.4.5.1
// and 5.4.5.2; IEEE 1722.1-2021 7.5.2 and 9.3.5.2.6).
TEST_F(Queued, BackToBackCommandsOfTwoControllersOweTheirNoticesInOrder)
{
    register_controller(CTLR);register_controller(CTLR+1);register_controller(CTLR+2);
    sent.clear();
    set_name(CTLR,0x41);
    EXPECT_TRUE(aecp_ready(&a))<<"(c) a command's notice owed in the queue does not hold the next record";
    set_name(CTLR+1,0x42);
    ASSERT_EQ(sent.size(),2u)<<"(b) each response is committed in its record's turn, and no notice yet";
    EXPECT_TRUE(!notice(sent[0].second)&&get(sent[0].second,26,8)==CTLR&&sent[0].second[46]==0x41)
        <<"(b) the first controller's response first";
    EXPECT_TRUE(!notice(sent[1].second)&&get(sent[1].second,26,8)==CTLR+1&&sent[1].second[46]==0x42)
        <<"(b) then the second's, taken while the first's notice is owed";
    EXPECT_EQ(a.owed_count,2u)<<"(c) both notices owed in the queue";
    drain();
    std::map<uint64_t,std::vector<std::pair<uint8_t,unsigned>>> to;   // each recipient's notices: name, sequence_id
    for(size_t k=2;k<sent.size();++k){
        const Bytes& f=sent[k].second;
        ASSERT_TRUE(notice(f))<<"(b) only notices follow the responses";
        EXPECT_EQ(get(f,36,2)&0x7fffu,16u)<<"a SET_NAME notice";
        to[get(f,26,8)].emplace_back(f[46],unsigned(get(f,34,2)));
    }
    const auto names=[&](uint64_t c){std::vector<uint8_t> v;for(auto &n:to[c])v.push_back(n.first);return v;};
    EXPECT_EQ(names(CTLR+2),(std::vector<uint8_t>{0x41,0x42}))<<"(a) in the order their commands were taken";
    EXPECT_EQ(names(CTLR),(std::vector<uint8_t>{0x42}))<<"(a) the first requester has the second's alone";
    EXPECT_EQ(names(CTLR+1),(std::vector<uint8_t>{0x41}))<<"(a) the second requester the first's alone";
    ASSERT_EQ(sent.size(),2u+4u)<<"(a) two notices, each to the two registered controllers not its requester";
    ASSERT_EQ(to[CTLR+2].size(),2u);
    EXPECT_EQ(to[CTLR+2][1].second,to[CTLR+2][0].second+1u)<<"(a) its sequence_id one on per notice";
    EXPECT_EQ(a.owed_count,0u);EXPECT_TRUE(aecp_ready(&a));
}

// (c): the queue is bounded, AECP is not ready while it is full and a record taken anyway is dropped; a poll sends the
// oldest notice and frees its slot, one a poll.
TEST_F(Queued, TheOwedQueueIsBoundedAndHoldsTheNextRecordWhileFull)
{
    register_controller(CTLR);register_controller(CTLR+1);
    sent.clear();
    set_name(CTLR,0x41);set_name(CTLR+1,0x42);
    ASSERT_EQ(a.owed_count,slots.size());
    EXPECT_FALSE(aecp_ready(&a))<<"(c) AECP is not ready while the queue is full";
    const uint32_t drops=a.busy_drops;
    set_name(CTLR,0x43);
    EXPECT_EQ(a.busy_drops,drops+1u)<<"(c) a record taken anyway is dropped, not answered";
    EXPECT_EQ(sent.size(),2u);
    EXPECT_TRUE(aecp_poll(&a))<<"a poll sends the oldest notice, and more are owed";
    EXPECT_EQ(sent.size(),3u)<<"one notice a poll";
    EXPECT_TRUE(notice(sent[2].second)&&sent[2].second[46]==0x41&&get(sent[2].second,26,8)==CTLR+1)
        <<"the oldest first";
    EXPECT_EQ(a.owed_count,1u);EXPECT_TRUE(aecp_ready(&a))<<"(c) its slot free, AECP is ready again";
    // the head has moved past the first slot: the next notice's tail wraps to it, and goes after the one ahead of it
    set_name(CTLR,0x44);
    ASSERT_EQ(a.owed_count,2u);
    sent.clear();drain();
    std::vector<uint8_t> names;
    for(auto &s:sent) if(notice(s.second)) names.push_back(s.second[46]);
    EXPECT_EQ(names,(std::vector<uint8_t>{0x42,0x44}))
        <<"the queue's tail wraps to its freed first slot, its notices in their order";
    EXPECT_EQ(a.owed_count,0u);
}

// (c): an integrator's queue deeper than the queue's 8-bit counts, or slots given with no storage or without the
// queue's operations, is refused.
TEST_F(Queued, AQueueTooDeepOrWithNoStorageIsRefused)
{
    aecp b{};auto c=cfg;
    c.owed_slots=256u;EXPECT_FALSE(aecp_init(&b,&c,&ports))<<"(c) a queue deeper than its 8-bit counts";
    c.owed_slots=slots.size();c.owed=nullptr;EXPECT_FALSE(aecp_init(&b,&c,&ports))<<"(c) slots with no storage";
    c.owed=slots.data();c.queue=nullptr;
    EXPECT_FALSE(aecp_init(&b,&c,&ports))<<"(c) slots without the queue's operations";
    c.queue=&aecp_owed_queue;EXPECT_TRUE(aecp_init(&b,&c,&ports))<<"the fixture's queue is taken";
}

// (a), (b): a notice longer than a slot stays in the response buffer, its response and its notice sent by the poll as
// before, after every notice owed in the queue ahead of it; the queue's walk meanwhile sends frame by frame. A slot
// holds every legal notice, so the longer one is a command past IEEE 1722.1-2021 9.2.2.6's 524 octets that the core
// still answers: 64 mappings.
TEST_F(Queued, ALongerNoticeWaitsInTheResponseBufferBehindTheQueue)
{
    register_controller(CTLR);register_controller(CTLR+1);register_controller(CTLR+2);
    sent.clear();
    set_name(CTLR,0x41);
    const Bytes rows=mappings(64);
    auto b=command(44,rows,CTLR+1);aecp_rx(&a,0,b.data(),b.size());
    ASSERT_GT(38u+rows.size(),AECP_OWED_BYTES)<<"(the mappings' notice is longer than a slot)";
    EXPECT_EQ(sent.size(),1u)<<"its response waits for the poll, as every notice's did";
    EXPECT_FALSE(aecp_ready(&a))<<"and the next record with it";
    drain();
    ASSERT_GE(sent.size(),2u);
    EXPECT_TRUE(!notice(sent[1].second)&&get(sent[1].second,26,8)==CTLR+1)<<"(b) the mappings' response first";
    std::map<uint64_t,std::vector<unsigned>> to;   // each recipient's notices, by command
    for(size_t k=2;k<sent.size();++k){
        const Bytes& f=sent[k].second;
        ASSERT_TRUE(notice(f));
        to[get(f,26,8)].push_back(unsigned(get(f,36,2)&0x7fffu));
        if((get(f,36,2)&0x7fffu)==44u){
            EXPECT_EQ(Bytes(f.begin()+38,f.end()),Bytes(sent[1].second.begin()+38,sent[1].second.end()))
                <<"the long notice is its response's every byte";
        }
    }
    EXPECT_EQ(to[CTLR+2],(std::vector<unsigned>{16u,44u}))<<"(a) the queue's notice first, then the long one";
    EXPECT_EQ(to[CTLR],(std::vector<unsigned>{44u}));EXPECT_EQ(to[CTLR+1],(std::vector<unsigned>{16u}));
    EXPECT_TRUE(aecp_ready(&a));
}

// The largest legal notice is queued (#894, the owner's decision of 2026-11-13, option A; IEEE 1722.1-2021 9.2.2.6): a
// burst of the AECP channel's 16 commands, ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS of 63 mappings alternating so
// that each changes state and notifies, each with a control_data_length of 524 octets, the most the clause allows, and
// so a notice of 550. Each is taken in its record's turn with no poll between them: its response is committed there and
// AECP stays ready until the queue is full; the polls send every notice, each recipient's in the order their commands
// were taken, each one its response's bytes, at the recipient's next sequence_id, and no requester its own.
TEST_F(QueuedBurst, ABurstOfTheLargestLegalNoticesIsQueued)
{
    register_controller(CTLR);register_controller(CTLR+1);register_controller(CTLR+2);
    sent.clear();
    const Bytes rows=mappings(63);
    for(unsigned k=0;k<burst.size();++k){
        ASSERT_TRUE(aecp_ready(&a))<<"(c) the queue has a slot for command "<<k;
        auto b=command(k%2u?45u:44u,rows,CTLR+k%2u);
        ASSERT_EQ(get(b,16,2)&0x7ffu,524u)<<"the largest legal control_data_length";
        aecp_rx(&a,0,b.data(),b.size());
        ASSERT_EQ(sent.size(),k+1u)<<"(b) command "<<k<<"'s response is committed in its record's turn";
        EXPECT_TRUE(!notice(sent[k].second)&&sent[k].second.size()==550u&&(get(sent[k].second,16,2)>>11)==0u)
            <<"a successful response of 550 octets";
    }
    EXPECT_EQ(a.owed_count,burst.size())<<"every notice owed in the queue, none in the response buffer";
    EXPECT_FALSE(aecp_ready(&a))<<"(c) AECP not ready while the queue is full";
    drain();
    std::map<uint64_t,std::vector<std::pair<unsigned,unsigned>>> to;   // each recipient's notices: command, sequence_id
    for(size_t k=burst.size();k<sent.size();++k){
        const Bytes& f=sent[k].second;
        ASSERT_TRUE(notice(f))<<"(b) only notices follow the responses";
        const unsigned cmd=unsigned(get(f,36,2)&0x7fffu);
        EXPECT_EQ(Bytes(f.begin()+38,f.end()),Bytes(sent[cmd-44u].second.begin()+38,sent[cmd-44u].second.end()))
            <<"each notice is its command's response (the burst's ADDs answer alike, and its REMOVEs)";
        to[get(f,26,8)].emplace_back(cmd,unsigned(get(f,34,2)));
    }
    EXPECT_EQ(sent.size(),burst.size()*3u)<<"16 notices to the third controller, 8 to each requester";
    std::vector<unsigned> each,adds,removes;
    for(unsigned k=0;k<burst.size();++k){each.push_back(44u+k%2u);(k%2u?removes:adds).push_back(44u+k%2u);}
    const auto cmds=[&](uint64_t c){std::vector<unsigned> v;for(auto &n:to[c])v.push_back(n.first);return v;};
    EXPECT_EQ(cmds(CTLR+2),each)<<"(a) in the order the commands were taken";
    EXPECT_EQ(cmds(CTLR),removes)<<"(a) the first requester has the other's alone";
    EXPECT_EQ(cmds(CTLR+1),adds)<<"(a) and the second the first's";
    for(size_t k=1;k<to[CTLR+2].size();++k)
        EXPECT_EQ(to[CTLR+2][k].second,to[CTLR+2][k-1].second+1u)<<"(a) its sequence_id one on per notice";
    EXPECT_EQ(a.owed_count,0u);EXPECT_TRUE(aecp_ready(&a));
}

// (a): a queued notice whose ring refuses a frame resumes at that recipient, each recipient sent it once, at its own
// next sequence_id.
TEST_F(Queued, AQueuedNoticeResumesAtItsRecipient)
{
    for(uint64_t c=0;c<4u;++c) register_controller(CTLR+c);
    sent.clear();
    set_name(CTLR,0x41);
    unsigned budget=1u;
    ON_CALL(mock,Send).WillByDefault([this,&budget](unsigned i,const uint8_t*p,size_t n,uint32_t c){
        if(budget==0u) return false;
        --budget;sent.emplace_back(i,Bytes(p,p+n));completions.push_back(c);return true;});
    EXPECT_TRUE(aecp_poll(&a))<<"a refused frame leaves the queued notice owed";
    EXPECT_EQ(sent.size(),2u);
    budget=100u;drain();
    std::map<uint64_t,unsigned> seen;
    for(auto &s:sent) if(notice(s.second)) ++seen[get(s.second,26,8)];
    EXPECT_EQ(seen,(std::map<uint64_t,unsigned>{{CTLR+1,1u},{CTLR+2,1u},{CTLR+3,1u}}))
        <<"(a) the walk resumes at the recipient it stopped at: each has the notice once";
    EXPECT_EQ(a.owed_count,0u);
}

// No slots: every notice stays in the response buffer and the next record waits for it, as before (#894: the
// integrator's depth, none at a point whose ledger has no room for it).
TEST_F(Core, WithNoOwedSlotsTheNextRecordWaitsForTheNotice)
{
    register_controller(CTLR);register_controller(CTLR+1);
    sent.clear();
    Bytes name=target(0,0,72);std::fill(name.begin()+8,name.end(),0x41);
    auto b=command(16,name,CTLR);aecp_rx(&a,0,b.data(),b.size());
    EXPECT_TRUE(sent.empty())<<"the response waits for the poll, with its notice";
    EXPECT_FALSE(aecp_ready(&a))<<"and the next record for both";
    drain();ASSERT_EQ(sent.size(),2u);EXPECT_TRUE(aecp_ready(&a));
    // the queue's operations given with no slots: a queue of none, as with neither
    aecp q{};auto c=cfg;c.queue=&aecp_owed_queue;ASSERT_TRUE(aecp_init(&q,&c,&ports));aecp_open(&q);
    std::swap(a,q);
    register_controller(CTLR);register_controller(CTLR+1);
    sent.clear();
    std::fill(name.begin()+8,name.end(),0x42);   // a name that changes the shared model's again, so it notifies
    b=command(16,name,CTLR+1);aecp_rx(&a,0,b.data(),b.size());
    EXPECT_TRUE(sent.empty())<<"with the queue's operations and no slots the response still waits for the poll";
    EXPECT_FALSE(aecp_ready(&a))<<"and the next record with it";
    drain();ASSERT_EQ(sent.size(),2u);EXPECT_TRUE(aecp_ready(&a));
    std::swap(a,q);
}

TEST_F(Core, EveryDescriptorAndReadFailures)
{
    for(const auto&d:descriptors){
        auto b=target(d.configuration,0,8);put(b,4,d.type,2);put(b,6,d.index,2);
        auto out=ask(4,b);ASSERT_EQ(out.size(),42u+d.length);
        EXPECT_EQ(Bytes(out.begin()+42,out.end()),Bytes(d.value,d.value+d.length))<<"every READ_DESCRIPTOR is byte exact";
    }
    ask(4,Bytes(7),7);auto b=Bytes(8);put(b,0,1,2);put(b,4,2,2);ask(4,b,7);
    put(b,0,0,2);put(b,4,0xffff,2);ask(4,b,2);
}

// #665: what a response sends never depends on what its buffer held. Every
// command number, a spread of body lengths and descriptor targets, every
// non-AEM message type, the notifications they cause and the asynchronous
// notices (lock expiry, controller probing) run on two fresh cores, one
// building over a zeroed buffer as the whole-frame clear did, one over a
// filled one; they must send the same frames, byte for byte.
TEST_F(Core, ResponsesDependOnNothingTheBufferHeld)
{
    struct Twin : Core { void TestBody() override {} };
    auto corpus=[](Core &c){
        c.register_controller(CTLR+1);c.register_controller(CTLR+2,AECP_TEST_INTERFACES-1);
        // Each command is answered, its notices fanned out, then 10 ms pass, so a
        // START's deadline expires before the next and the clock reaches every
        // lock expiry and controller probe on the way.
        auto feed=[&c](const Bytes &frame){aecp_rx(&c.a,0,frame.data(),frame.size());c.drain();c.ms+=10;c.drain();};
        std::vector<Bytes> bodies={{},Bytes(2,0x5a),Bytes(16,0xff),Bytes(140,0x33)};
        for(unsigned type:{0u,1u,2u,5u,6u,9u,13u,14u,15u,26u,36u})for(size_t size:{4u,8u,12u,16u,72u,84u}){
            auto b=target(type,0,size);for(size_t k=4;k<size;++k)b[k]=uint8_t(k==4?0:k);bodies.push_back(b);
        }
        for(unsigned cmd=0;cmd<80;++cmd)for(auto &b:bodies)feed(command(cmd,b));
        auto entry=[](unsigned cmd,const Bytes &payload){
            Bytes e(8);put(e,0,payload.size(),2);put(e,6,cmd,2);e.insert(e.end(),payload.begin(),payload.end());return e;};
        Bytes dynamic=entry(15,target(5,0));
        for(auto &e:{entry(17,target(0,0,8)),entry(41,target(9,0)),entry(9,target(6,0))})dynamic.insert(dynamic.end(),e.begin(),e.end());
        feed(command(75,dynamic));
        for(unsigned msg:{2u,4u,8u})for(auto &b:bodies)feed(command(0,b,CTLR,0,msg));
        for(unsigned type:{0u,1u,2u,3u})for(size_t size:{6u,8u,16u,20u}){
            Bytes m(size);m[0]=0xc5;m[1]=0x0a;m[2]=0xc1;m[3]=0;put(m,4,type,2);feed(command(0x001b,m,CTLR,0,6));
        }
        feed(command(36,{},CTLR+1));
        for(unsigned n=0;n<4;++n){aecp_changed(&c.a,5,0,1u<<n);aecp_changed(&c.a,6,0,1u<<n);}
        aecp_changed(&c.a,9,0,6);aecp_changed(&c.a,36,0,8);c.drain();
        // The lock expires 60 s on, in a poll that starts with nothing owed, while
        // CTLR+1 stays registered by asking every 20 s: its notice must leave.
        feed(command(1,Bytes(16)));
        for(unsigned n=0;n<3;++n){c.ms+=20000;c.drain();feed(command(2,{},CTLR+1));}
        for(unsigned n=0;n<8;++n){c.ms+=30000;c.drain();c.ms+=300;c.drain();}
    };
    // Every path that clears a body of its own sends at least one frame here.
    auto covered=[](const Core &c){
        bool unlock=false;
        bool hdcp=false;
        bool mvu=false;
        bool dynamic=false;
        bool notice=false;
        for(auto &f:c.sent){
            const unsigned cmd=unsigned(get(f.second,36,2));
            const unsigned msg=f.second[15]&15u;
            unlock|=cmd==0x8001u;hdcp|=msg==9u;mvu|=msg==7u;dynamic|=msg==1u&&cmd==75u;
            notice|=msg==1u&&(cmd&0x8000u)&&cmd!=0x8001u;
        }
        return unlock&&hdcp&&mvu&&dynamic&&notice;
    };
    Twin cleared;cleared.SetUp();cleared.poison=0;cleared.sent.clear();corpus(cleared);
    poison=0xa5;sent.clear();corpus(*this);
    ASSERT_EQ(sent.size(),cleared.sent.size())<<"the same frames leave";
    ASSERT_GT(sent.size(),2000u)<<"the corpus answers";
    ASSERT_TRUE(covered(*this))<<"the corpus sends an unlock notice, HDCP, MVU and dynamic responses and notices";
    for(size_t n=0;n<sent.size();++n){
        ASSERT_EQ(sent[n],cleared.sent[n])<<"frame "<<n<<" (command "<<get(sent[n].second,36,2)<<
            ") is the same over a filled buffer and a cleared one";
    }
}

TEST_F(Core, RootDescriptorConfigurationIsIgnored)
{
    for(unsigned type:{0u,1u})for(unsigned cfg_index:{1u,65535u}){
        auto b=target(cfg_index,0,8);put(b,4,type,2);
        auto out=ask(4,b);auto &d=desc(type);
        EXPECT_EQ(get(out,38,2),0u)<<"root response configuration is zero";
        EXPECT_EQ(Bytes(out.begin()+42,out.end()),Bytes(d.value,d.value+d.length))
            <<"root descriptor ignores received configuration";
        put(b,6,65535,2);out=ask(4,b,2);
        EXPECT_EQ(get(out,38,2),0u)<<"invalid root index still normalizes configuration";
    }
    auto b=target(1,0,8);put(b,4,5,2);ask(4,b,7);
    put(b,0,0,2);ask(4,b);
}

TEST_F(Core, CrossInstanceInputsAreRefusedInsideRealCallbacks)
{
    aecp other{};auto other_events=events;auto other_cfg=cfg;
    other_cfg.events=other_events.data();
    for(unsigned entry=0;entry<17;++entry){
        ASSERT_TRUE(aecp_init(&other,&other_cfg,&ports));
        auto before=other;auto source_count=a.reentries;
        ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){
            callback_input(entry,other,other_cfg,ports);
        });
        auto body=target(26,0,5);body[4]=(entry%2==0)?255:0;ask(24,body);
        EXPECT_EQ(a.reentries-source_count+other.reentries-before.reentries,1u)
            <<"every cross-instance public input counts its refusal: "<<entry;
        before.reentries=other.reentries;
        EXPECT_EQ(std::memcmp(&before,&other,sizeof other),0)
            <<"cross-instance input leaves destination state intact: "<<entry;
    }
    ON_CALL(mock,Changed).WillByDefault([](aecp_change,uint16_t,uint16_t){});
    aecp_open(&other);EXPECT_TRUE(other.open)<<"port guard clears after return";
}

TEST_F(Core, UnsupportedAndAcquire)
{
    for(unsigned cmd:{3,5,11,13,19,29,72,74,0x3fff}){
        Bytes body={1,2,3,4,5};auto out=ask(cmd,body,1);
        EXPECT_EQ(Bytes(out.begin()+38,out.end()),body)<<"unsupported command echoes its exact body";
    }
    auto out=ask(0,Bytes(16,0xff),11);EXPECT_EQ(get(out,42,8),0u)<<"ACQUIRE never grants ownership";
    ask(0,Bytes(15),7);
    for(unsigned length:{3u,4u,5u}){
        Bytes identify={0,26,0,7,0xff};identify.resize(length);
        auto refusal=ask(38,identify,7);identify.resize(4);
        EXPECT_EQ(Bytes(refusal.begin()+38,refusal.end()),identify)<<"identify refusal preserves descriptor fields";
    }
}

// #891: the AEM command_type is the 15 bits after the u bit (IEEE 1722.1-2021 9.2.1.2). A command with bit 14 set
// is none this entity implements, so it is NOT_IMPLEMENTED, its own command_type echoed, and never taken as the
// command its low 14 bits name: 0x4024 is not REGISTER_UNSOLICITED_NOTIFICATION, nor 0x4000 ACQUIRE_ENTITY.
TEST_F(Core, ACommandTypeWithBit14SetIsAnsweredAsItself)
{
    for(unsigned cmd:{0x4000u,0x4004u,0x4024u,0x7ff0u,0x7fffu}){
        Bytes body={1,2,3,4,5};auto out=ask(cmd,body,1);
        EXPECT_EQ(get(out,36,2),cmd)<<"a 15-bit command_type is echoed as received: "<<cmd;
        EXPECT_EQ(Bytes(out.begin()+38,out.end()),body)<<"a 15-bit command_type is NOT_IMPLEMENTED with its body: "<<cmd;
    }
    EXPECT_EQ(a.used[0],0u)<<"0x4024 registers no controller";
}

// #891: a probe's reply is a solicited CONTROLLER_AVAILABLE response, u clear and command_type 3 in its 15 bits
// (IEEE 1722.1-2021 9.2.1.2); 0x4003 is another command_type's response and answers no probe.
TEST_F(Core, AProbeReplyIsCommandType3InFifteenBits)
{
    register_controller();sent.clear();ms=42345;drain();ASSERT_EQ(sent.size(),1u);
    auto reply=sent[0].second;put(reply,0,MAC,6);put(reply,6,CMAC,6);reply[15]=1;
    ASSERT_EQ(get(reply,36,2),3u);
    for(unsigned type:{0x4003u,0x8003u,0xc003u}){
        auto other=reply;put(other,36,type,2);aecp_rx(&a,0,other.data(),other.size());
        EXPECT_EQ(a.registry[0][0].probing,1u)<<"a response of command_type bits other than 3 answers no probe: "<<type;
    }
    EXPECT_EQ(a.ignored,3u);
    aecp_rx(&a,0,reply.data(),reply.size());EXPECT_EQ(a.registry[0][0].probing,0u);
}

TEST_F(Core, LockQueriesAndExpiry)
{
    Bytes b(16);auto out=ask(1,b);EXPECT_EQ(get(out,42,8),CTLR);
    uint64_t owner=0;EXPECT_TRUE(aecp_locked(&a,&owner));EXPECT_EQ(owner,CTLR);
    ask(1,b,3,CTLR+1);ask(1,b);
    out=ask(2);EXPECT_EQ(get(out,38,4),2u);EXPECT_EQ(get(out,50,8),CTLR);
    put(b,0,1,4);ask(1,b);EXPECT_FALSE(aecp_locked(&a,&owner));EXPECT_EQ(owner,0u);
    ask(1,b);put(b,12,5,4);ask(1,b,11);ask(1,Bytes(15),7);
    register_controller(CTLR+1);ask(1,Bytes(16));sent.clear();
    ms=59999;drain();EXPECT_TRUE(a.locked);sent.clear();ms=60000;drain();
    EXPECT_FALSE(a.locked)<<"lock expires at exactly sixty seconds";
    auto it=std::find_if(sent.begin(),sent.end(),[](auto&v){return get(v.second,36,2)==0x8001;});
    ASSERT_NE(it,sent.end());EXPECT_EQ(get(it->second,42,8),0u);
}

// The platform's applied port (#665). While it is false every change is
// refused by the lock check before it changes anything, ENTITY_MISBEHAVING,
// with what that command's lock refusal reports; reads are answered (#665;
// IEEE 1722.1-2021 7.4.15.1).
TEST_F(Core, AChangeThePlatformHasNotAppliedPromisesNothing)
{
    auto map=[](unsigned type){Bytes b=target(type,0,16);put(b,4,1,2);put(b,10,1,2);put(b,12,1,2);return b;};
    Bytes format=target(5,0,12);put(format,4,get(desc(5).value+74,8),8);
    Bytes info=target(6,0,84);put(info,4,0x20000000,4);put(info,24,4321,4);
    Bytes name=target(0,0,72);put(name,4,1,2);std::fill(name.begin()+8,name.end(),0x5a);
    Bytes rate=target(2,0,8);std::copy_n(desc(2).value+get(desc(2).value+140,2),4,rate.begin()+4);
    Bytes clock=target(36,0,8);put(clock,4,get(desc(36).value+70,2),2);
    Bytes identify=target(26,0,5);identify[4]=255;
    const std::vector<std::pair<unsigned,Bytes>> changes={{1,Bytes(16)},{6,Bytes(4)},{8,format},{14,info},
        {16,name},{20,rate},{22,clock},{24,identify},{34,target(5,0)},{35,target(5,0)},{44,map(14)},{45,map(15)}};
    unsigned noted=0;
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){++noted;});
    register_controller();register_controller(CTLR+1);
    // what each lock refusal reports, under another controller's lock
    ask(1,Bytes(16),0,CTLR+1);std::vector<Bytes> locked;
    for(const auto &[cmd,body]:changes){auto out=ask(cmd,body,3);locked.emplace_back(out.begin()+38,out.end());}
    Bytes unlock(16);put(unlock,0,1,4);ask(1,unlock,0,CTLR+1);
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    for(size_t k=0;k<changes.size();++k){
        const auto &[cmd,body]=changes[k];
        noted=0;auto out=ask(cmd,body,10);
        EXPECT_EQ(noted,0u)<<"command "<<cmd<<" refused before it changes anything";
        EXPECT_EQ(sent.size(),1u)<<"command "<<cmd<<": the refusal alone";
        Bytes refusal(out.begin()+38,out.end());
        if(cmd==1){EXPECT_EQ(get(out,42,8),0u)<<"LOCK_ENTITY reports the lock in force: none";}
        else EXPECT_EQ(refusal,locked[k])<<"command "<<cmd<<": the refusal reports what its lock refusal reports";
    }
    auto control=ask(24,identify,10);EXPECT_EQ(control[42],0u)<<"the IDENTIFY in force, not the one asked";
    auto stream=ask(14,info,10);EXPECT_NE(get(stream,62,4),4321u)<<"the latency in force, not the one asked";
    EXPECT_EQ(a.identify,0u);EXPECT_FALSE(a.locked);EXPECT_EQ(maps[0].count,0u);EXPECT_FALSE(a.start_pending);
    for(unsigned cmd:{7u,25u,43u}){
        auto out=ask(cmd,cmd==25?target(26,0):cmd==43?target(14,0,8):Bytes(4));
        EXPECT_EQ(get(out,16,2)>>11,0u)<<"a read is still answered: "<<cmd;
    }
    ask(10,Bytes(4),1);ask(0,Bytes(16),11);ask(36);
    // under a lock of its own, LOCK_ENTITY's refusal names that lock's owner
    ON_CALL(mock,Applied).WillByDefault(Return(true));ask(1,Bytes(16));
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    EXPECT_EQ(get(ask(1,unlock,10),42,8),CTLR);EXPECT_EQ(get(ask(1,unlock,3,CTLR+1),42,8),CTLR)
        <<"another controller is still refused by the lock itself";
}

// A change of face state the platform has not applied after it waits, undone:
// IN_PROGRESS at once with the values in force, so every read meanwhile reports
// them, and no other change is taken. Applied within AECP_WAIT_MS it is done
// again and answered SUCCESS, then notified; not applied, it stays undone and
// answers ENTITY_MISBEHAVING with the values in force, notifying no one (#665;
// IEEE 1722.1-2021 7.4, 7.5.2, 9.3.2.6; Milan v1.2 5.4.5.2).
TEST_F(Core, AChangeThePlatformHasNotAppliedWaitsUndoneAndIsAnsweredOnce)
{
    bool face=true,late=true;unsigned noted=0;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){++noted;face=face&&!late;});
    register_controller();register_controller(CTLR+1);
    Bytes identify=target(26,0,5);identify[4]=255;
    auto first=ask(24,identify,AECP_IN_PROGRESS);
    EXPECT_EQ(first[42],0u)<<"IN_PROGRESS reports the IDENTIFY in force";
    EXPECT_EQ(sent.size(),1u)<<"IN_PROGRESS alone";
    EXPECT_EQ(a.identify,0u)<<"the change waits undone";EXPECT_EQ(desc(26).value[108],0u)<<"in its descriptor too";
    EXPECT_EQ(ask(25,target(26,0))[42],0u)<<"GET_CONTROL reports the value in force";
    auto view=ask(4,{0,0,0,0,0,26,0,0});EXPECT_EQ(view[42+108],0u)<<"so does READ_DESCRIPTOR";
    Bytes off=identify;off[4]=0;
    EXPECT_EQ(ask(24,identify,AECP_ENTITY_MISBEHAVING,CTLR+1)[42],0u)<<"a second change is refused, with the value in force";
    EXPECT_EQ(get(ask(1,Bytes(16),AECP_ENTITY_MISBEHAVING,CTLR+1),42,8),0u)<<"a lock too, with the lock in force";
    EXPECT_FALSE(a.locked);EXPECT_EQ(noted,1u)<<"neither changes anything";
    // applied: done again, answered once, then notified
    late=false;face=true;sent.clear();drain();
    ASSERT_EQ(sent.size(),2u)<<"the final response, then its notification";
    EXPECT_EQ(get(sent[0].second,16,2)>>11,0u);EXPECT_EQ(sent[0].second[42],255u);
    EXPECT_EQ(get(sent[0].second,26,8),CTLR);EXPECT_EQ(get(sent[0].second,34,2),0x1234u)<<"the command's own sequence";
    EXPECT_EQ(get(sent[1].second,36,2),0x8018u);
    EXPECT_EQ(get(sent[1].second,26,8),CTLR+1)<<"notified to the other controller, not the one that asked";
    EXPECT_EQ(a.identify,255u)<<"done again once applied";EXPECT_EQ(desc(26).value[108],255u);
    EXPECT_EQ(noted,2u)<<"handed to the platform again once done";
    // each command of AECP_WAITS, not applied: it waits its whole bound and stays undone
    Bytes format=target(5,0,12);put(format,4,get(desc(5).value+74,8),8);
    Bytes info=target(6,0,84);put(info,4,0x20000000,4);put(info,24,4321,4);
    Bytes clock=target(36,0,8);put(clock,4,get(desc(36).value+70,2),2);
    Bytes unlock(16);put(unlock,0,1,4);
    auto state=[&]{Bytes b(values.begin(),values.end());for(auto &e:events)b.push_back(e.overrides);
        auto word=[&](uint64_t v,unsigned n){for(unsigned k=0;k<n;++k)b.push_back(uint8_t(v>>(8*k)));};
        for(auto l:latency)word(l,4);
        word(a.identify,1);word(a.locked,1);word(a.lock_owner,8);word(a.lock_deadline,4);word(a.configuration,2);
        return b;};
    const std::vector<std::pair<unsigned,Bytes>> waits={{1,Bytes(16)},{1,unlock},{6,Bytes(4)},{8,format},{14,info},
        {22,clock},{24,off}};
    for(const auto &[cmd,body]:waits){
        late=true;face=true;noted=0;const auto before=state();
        auto in=ask(cmd,body,AECP_IN_PROGRESS);
        EXPECT_EQ(state(),before)<<"command "<<cmd<<" waits undone";
        sent.clear();ms+=AECP_WAIT_MS-1;drain();EXPECT_TRUE(sent.empty())<<"command "<<cmd<<" waits its whole bound";
        ms+=1;drain();
        ASSERT_EQ(sent.size(),1u)<<"command "<<cmd<<": one final response, no notification";
        auto out=sent[0].second;
        EXPECT_EQ(get(out,16,2)>>11,AECP_ENTITY_MISBEHAVING)<<cmd;EXPECT_EQ(get(out,36,2),cmd);
        EXPECT_EQ(get(out,26,8),CTLR);EXPECT_EQ(get(out,34,2),0x1234u);EXPECT_EQ(sent[0].first,0u);
        EXPECT_EQ(Bytes(out.begin()+38,out.end()),Bytes(in.begin()+38,in.end()))
            <<"command "<<cmd<<": the values in force, as IN_PROGRESS reported them";
        EXPECT_EQ(state(),before)<<"command "<<cmd<<" stays undone";
        EXPECT_EQ(noted,2u)<<"command "<<cmd<<": the platform is given the values in force again";
        // once the platform applied them, the same command succeeds at once
        late=false;face=true;sent.clear();auto done=ask(cmd,body);
        EXPECT_EQ(sent.size(),2u)<<"command "<<cmd<<": SUCCESS, then its notification";
        if(cmd==1&&body==Bytes(16)){EXPECT_TRUE(a.locked);}
    }
    EXPECT_EQ(latency[0],4321u);EXPECT_FALSE(a.locked);EXPECT_EQ(a.identify,0u);
    // a change of no face state does not wait: the platform's apply is its own
    late=true;face=true;Bytes name=target(0,0,72);put(name,4,1,2);std::fill(name.begin()+8,name.end(),0x5a);
    sent.clear();ask(16,name);EXPECT_EQ(sent.size(),2u)<<"SET_NAME: SUCCESS and its notification";
    EXPECT_FALSE(a.waiting);
    // a response that cannot leave yet holds the outcome back
    late=true;face=true;identify[4]=255;ask(24,identify,AECP_IN_PROGRESS);
    room=false;late=false;face=true;drain();EXPECT_TRUE(a.response_owed);EXPECT_FALSE(a.waiting);
    room=true;sent.clear();drain();ASSERT_EQ(sent.size(),2u);EXPECT_EQ(get(sent[0].second,16,2)>>11,0u);
}

// Milan v1.2 5.4.2.2: the lock expires at sixty seconds whether or not the
// platform applies the release; its notification is sent once it does, however
// late, and no change is taken before it (#665).
TEST_F(Core, ALockExpiryIsNotifiedOnceThePlatformAppliedTheRelease)
{
    bool face=true;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    register_controller(CTLR+1);ask(1,Bytes(16));EXPECT_TRUE(a.locked);
    face=false;sent.clear();ms=60000;drain();
    EXPECT_FALSE(a.locked)<<"the lock still expires at sixty seconds";
    auto unlocks=[&]{return std::count_if(sent.begin(),sent.end(),[](auto&v){return get(v.second,36,2)==0x8001;});};
    EXPECT_EQ(unlocks(),0)<<"no unlock notification while the platform has not applied the release";
    Bytes identify=target(26,0,5);identify[4]=255;
    EXPECT_EQ(ask(24,identify,AECP_ENTITY_MISBEHAVING)[42],0u)<<"no change while the release is not applied";
    face=true;
    EXPECT_EQ(ask(24,identify,AECP_ENTITY_MISBEHAVING)[42],0u)<<"nor once applied, before its notification";
    ASSERT_EQ(unlocks(),1)<<"the expiry, notified once applied";
    auto it=std::find_if(sent.begin(),sent.end(),[](auto&v){return get(v.second,36,2)==0x8001;});
    EXPECT_EQ(get(it->second,26,8),CTLR+1);EXPECT_EQ(get(it->second,42,8),0u);EXPECT_EQ(get(it->second,38,4),1u);
    sent.clear();ms+=60000;drain();EXPECT_EQ(unlocks(),0)<<"once";
    // a notification that cannot leave yet is kept until it can
    ask(1,Bytes(16));room=false;sent.clear();ms+=60000;drain();
    EXPECT_FALSE(a.locked);EXPECT_TRUE(a.notify)<<"the expiry's notification waits for room";
    room=true;drain();EXPECT_EQ(unlocks(),1)<<"and leaves once there is";
    ask(24,identify);EXPECT_EQ(a.identify,255u)<<"changes are taken again";
}

// A lock released at its expiry holds, by its owner, for every response and
// read until the platform applied the release: ENTITY_AVAILABLE, the lock the
// ACMP owner reads, LOCK_ENTITY's locked_id and every refusal report it, so
// another controller is refused by the lock itself and its owner as every
// change is while one waits (#665; Milan v1.2 5.4.2.2, 5.4.4.2; IEEE
// 1722.1-2021 7.4.2, 7.4.3).
TEST_F(Core, AnExpiredLockHoldsByItsOwnerUntilThePlatformAppliedItsRelease)
{
    bool face=true;unsigned released=0;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change kind,uint16_t,uint16_t){released+=kind==AECP_CHANGE_LOCK;});
    register_controller(CTLR+1);ask(1,Bytes(16));released=0;
    auto unlocks=[&]{return std::count_if(sent.begin(),sent.end(),[](auto&v){return get(v.second,36,2)==0x8001;});};
    face=false;sent.clear();ms=60000;drain();
    EXPECT_EQ(released,1u)<<"the release is given to the platform at sixty seconds";
    EXPECT_EQ(unlocks(),0)<<"and not notified";
    for(uint64_t id:{CTLR+1,CTLR}){
        auto available=ask(2,{},0,id);
        EXPECT_EQ(get(available,38,4),2u)<<"ENTITY_AVAILABLE reports the lock in force: locked";
        EXPECT_EQ(get(available,50,8),CTLR)<<"by its owner";
    }
    uint64_t owner=0;
    EXPECT_TRUE(aecp_locked(&a,&owner))<<"the lock the ACMP owner reads is the lock in force";EXPECT_EQ(owner,CTLR);
    Bytes unlock(16);put(unlock,0,1,4);
    auto refused=ask(1,Bytes(16),AECP_ENTITY_LOCKED,CTLR+1);
    EXPECT_EQ(get(refused,16,2)>>11,AECP_ENTITY_LOCKED)
        <<"another controller's LOCK_ENTITY is refused by the lock in force, naming its owner";
    EXPECT_EQ(get(refused,42,8),CTLR)<<"another controller's LOCK_ENTITY is refused by the lock in force, naming its owner";
    EXPECT_EQ(get(ask(1,unlock,AECP_ENTITY_MISBEHAVING),42,8),CTLR)<<"the owner's as every change is, naming it";
    Bytes identify=target(26,0,5);identify[4]=255;
    EXPECT_EQ(ask(24,identify,AECP_ENTITY_LOCKED,CTLR+1)[42],0u)<<"so is another controller's change";
    EXPECT_EQ(ask(24,identify,AECP_ENTITY_MISBEHAVING)[42],0u)<<"and the owner's";
    EXPECT_EQ(get(set_system_id(0x0102030405060708,CTLR+1),16,2)>>11,AECP_NOT_IMPLEMENTED)
        <<"another controller's SET_SYSTEM_UNIQUE_ID keeps its status under the lock in force";
    auto suid=set_system_id(0x0102030405060708);
    EXPECT_EQ(get(suid,16,2)>>11,AECP_ENTITY_MISBEHAVING);EXPECT_EQ(get(suid,46,8),0u)<<"the owner's is refused";
    EXPECT_EQ(released,1u)<<"no refusal changes anything";EXPECT_EQ(a.system_id,0u);EXPECT_EQ(a.identify,0u);
    // applied: notified once, then released for every reader
    face=true;sent.clear();drain();
    ASSERT_EQ(unlocks(),1)<<"the expiry, notified once applied";
    auto available=ask(2,{},0,CTLR+1);
    EXPECT_EQ(get(available,38,4),0u)<<"read unlocked once notified";
    EXPECT_EQ(get(available,50,8),0u)<<"read unlocked once notified, with no owner";
    EXPECT_FALSE(aecp_locked(&a,&owner));EXPECT_EQ(owner,0u)<<"read unlocked once notified, with no owner";
    EXPECT_EQ(get(ask(1,Bytes(16),0,CTLR+1),42,8),CTLR+1)<<"another controller takes it";
}

// An MVU SET_SYSTEM_UNIQUE_ID while a change waits, or while the platform has
// not applied one, is refused as every change is: ENTITY_MISBEHAVING with the
// identifier in force, changing nothing. Under another controller's lock it
// keeps its own status (#665; Milan v1.2 5.4.4.2; IEEE 1722.1-2021 9.3.2.6).
TEST_F(Core, ASystemIdChangeWhileOneWaitsIsRefusedAsEveryChangeIs)
{
    bool face=true;
    bool late=false;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){face=face&&!late;});
    constexpr uint64_t IN_FORCE=0x0102030405060708;
    constexpr uint64_t ASKED=0x1112131415161718;
    EXPECT_EQ(get(set_system_id(IN_FORCE),16,2)>>11,0u);
    late=true;Bytes identify=target(26,0,5);identify[4]=255;ask(24,identify,AECP_IN_PROGRESS);
    ASSERT_TRUE(a.waiting);
    auto out=set_system_id(ASKED);
    EXPECT_EQ(get(out,16,2)>>11,AECP_ENTITY_MISBEHAVING)<<"refused while a change waits, as every change is";
    ASSERT_EQ(out.size(),54u);EXPECT_EQ(get(out,46,8),IN_FORCE)<<"with the identifier in force";
    ms+=AECP_WAIT_MS;sent.clear();drain();ASSERT_FALSE(a.waiting);ASSERT_FALSE(face)<<"the wait failed";
    out=set_system_id(ASKED);
    EXPECT_EQ(get(out,16,2)>>11,AECP_ENTITY_MISBEHAVING)<<"and after the wait failed, while the platform has not applied it";
    ASSERT_EQ(out.size(),54u);EXPECT_EQ(get(out,46,8),IN_FORCE)<<"with the identifier in force";
    EXPECT_EQ(a.system_id,IN_FORCE)<<"neither changes anything";
    // another controller's lock keeps its own status, applied or not
    late=false;face=true;ask(1,Bytes(16),0,CTLR+1);
    for(bool applied:{false,true}){
        face=applied;
        EXPECT_EQ(get(set_system_id(ASKED),16,2)>>11,AECP_NOT_IMPLEMENTED)<<"under another controller's lock";
    }
    Bytes unlock(16);put(unlock,0,1,4);ask(1,unlock,0,CTLR+1);
    out=set_system_id(ASKED);EXPECT_EQ(get(out,16,2)>>11,0u);EXPECT_EQ(get(out,46,8),ASKED)<<"taken once applied";
}

// A change that waits is answered on the interface it came in on, from that
// interface's address, though a command on another interface was answered
// meanwhile; so are its IN_PROGRESS and its failure (#665; IEEE 1722.1-2021
// 9.3.2.6).
TEST_F(Core, AWaitingChangeIsAnsweredOnTheInterfaceItCameIn)
{
    bool face=true;
    bool late=true;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){face=face&&!late;});
    const unsigned asked=AECP_TEST_INTERFACES-1u;   // interface 1 at two interfaces
    for(unsigned value:{255u,0u}){
        const bool taken=value!=0u;
        Bytes identify=target(26,0,5);identify[4]=(uint8_t)value;
        late=true;face=true;ask(24,identify,AECP_IN_PROGRESS,CTLR,asked);
        EXPECT_EQ(sent.front().first,asked)<<"IN_PROGRESS leaves on the interface the command came in on";
        ask(25,target(26,0),0,CTLR+7,0);EXPECT_EQ(sent.front().first,0u)<<"a read on interface 0 is answered there";
        sent.clear();
        if(taken){late=false;face=true;}else{ms+=AECP_WAIT_MS;}
        drain();
        ASSERT_FALSE(sent.empty())<<"the final response";
        const auto &[egress,out]=sent.front();
        EXPECT_EQ(get(out,16,2)>>11,taken?0u:unsigned(AECP_ENTITY_MISBEHAVING));EXPECT_EQ(get(out,36,2),24u);
        EXPECT_EQ(egress,asked)<<(taken?"SUCCESS":"ENTITY_MISBEHAVING")<<" leaves on the interface the command came in on";
        EXPECT_EQ(get(out,6,6),MAC+asked)<<"from its address";EXPECT_EQ(get(out,0,6),CMAC);
        EXPECT_EQ(get(out,26,8),CTLR);
    }
    EXPECT_EQ(a.identify,255u);
}

// #950 (IEEE 1722.1-2021 7.4.9, 8.2): a SET_STREAM_FORMAT that waits for the platform makes its running check again
// once applied, before it is done again. At every stream of the configuration in force (input 0, the CRF input and
// every STREAM_OUTPUT among them), a STREAM_INPUT bound or a STREAM_OUTPUT streaming meanwhile keeps its format in
// force and is answered STREAM_IS_RUNNING, the status its dispatch gives, notifying no one and giving the platform
// the values in force again; a stream the check cannot observe is answered ENTITY_MISBEHAVING. An input is judged by
// its binding alone and an output by its streaming alone, as at the dispatch, and the check is brief (#894).
TEST_F(Core, AWaitingFormatChangeMakesItsRunningCheckAgainOnceApplied)
{
    bool face=true,late=true;unsigned noted=0;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){++noted;face=face&&!late;});
    register_controller();register_controller(CTLR+1);
    struct Case{bool own,other,observable;unsigned status;const char *why;};
    unsigned inputs=0,outputs=0;
    for(auto &d:descriptors){
        if((d.type!=5&&d.type!=6)||d.configuration!=a.configuration)continue;
        const bool input=d.type==5;
        (input?inputs:outputs)+=1;
        const std::string what=std::string(input?"STREAM_INPUT ":"STREAM_OUTPUT ")+std::to_string(d.index);
        Bytes format=target(d.type,d.index,12);put(format,4,get(d.value+74,8),8);
        auto state=[&]{Bytes b(d.value,d.value+d.length);b.push_back(events[&d-descriptors.data()].overrides);
                       return b;};
        // the refusals first: each leaves the change undone, so the same command waits again
        const Case cases[]={
            {true,false,true,AECP_STREAM_IS_RUNNING,input?"bound meanwhile":"streaming meanwhile"},
            {false,false,false,AECP_ENTITY_MISBEHAVING,"not observable once applied"},
            {false,true,true,AECP_SUCCESS,input?"streaming but not bound":"bound but not streaming"}};
        for(const Case &c:cases){
            late=true;face=true;noted=0;bound=false;streaming=false;observations=true;
            const auto before=state();
            auto in=ask(8,format,AECP_IN_PROGRESS);
            ASSERT_TRUE(a.waiting)<<what<<": the change waits";
            EXPECT_EQ(state(),before)<<what<<": the change waits undone";
            // settled while it waits, then applied
            (input?bound:streaming)=c.own;(input?streaming:bound)=c.other;observations=c.observable;
            late=false;face=true;briefs.clear();sent.clear();drain();
            ASSERT_FALSE(sent.empty())<<what<<", "<<c.why<<": the final response";
            const auto out=sent[0].second;
            EXPECT_EQ(get(out,16,2)>>11,c.status)
                <<"a waiting SET_STREAM_FORMAT makes its running check again once applied: "<<what<<", "<<c.why;
            EXPECT_EQ(get(out,36,2),8u);EXPECT_EQ(get(out,26,8),CTLR);
            EXPECT_EQ(get(out,34,2),0x1234u)<<"the command's own sequence";
            EXPECT_FALSE(briefs.empty())<<what<<": the check is made again";
            EXPECT_EQ(briefs,std::vector<bool>(briefs.size(),true))<<what<<": the check made again is brief";
            if(c.status==AECP_SUCCESS){
                EXPECT_EQ(sent.size(),2u)<<what<<", "<<c.why<<": SUCCESS, then its notification";
                EXPECT_NE(state(),before)<<what<<", "<<c.why<<": done again";
                continue;
            }
            EXPECT_EQ(sent.size(),1u)<<what<<", "<<c.why<<": one final response, no notification";
            EXPECT_EQ(Bytes(out.begin()+38,out.end()),Bytes(in.begin()+38,in.end()))
                <<what<<", "<<c.why<<": the format in force, as IN_PROGRESS reported it";
            EXPECT_EQ(state(),before)<<"a refused waiting SET_STREAM_FORMAT stays undone: "<<what<<", "<<c.why;
            EXPECT_EQ(noted,2u)<<what<<", "<<c.why<<": the platform is given the values in force again";
            EXPECT_FALSE(a.waiting);
        }
    }
    bound=false;streaming=false;observations=true;
    EXPECT_GE(inputs,2u)<<"input 0 and the CRF input at least";EXPECT_GE(outputs,2u);
    // the refusal ends with the wait: another change is taken at once
    late=false;face=true;Bytes identify=target(26,0,5);identify[4]=255;ask(24,identify);
    EXPECT_EQ(a.identify,255u)<<"the refusal ends with the wait";
}

TEST_F(Core, NamesAndDescriptorOverlay)
{
    for(auto&d:descriptors){
        if(!(d.type==0||d.type==1||d.type==2||d.type==5||d.type==6||d.type==9||d.type==10||d.type==20||d.type==26||d.type==36))continue;
        for(unsigned name=0;name<(d.type==0?2u:1u);++name){
            auto b=target(d.type,d.index,72);put(b,4,name,2);
            std::fill(b.begin()+8,b.end(),uint8_t(0x41+name));
            auto out=ask(16,b);EXPECT_EQ(Bytes(out.begin()+46,out.end()),Bytes(b.begin()+8,b.end()));
            auto getbody=Bytes(b.begin(),b.begin()+8);out=ask(17,getbody);
            EXPECT_EQ(Bytes(out.begin()+46,out.end()),Bytes(b.begin()+8,b.end()))<<"GET_NAME returns the accepted name";
            unsigned offset=d.type==0?(name==0?48:180):4; // IEEE Table 7-2
            EXPECT_EQ(Bytes(d.value+offset,d.value+offset+64),Bytes(b.begin()+8,b.end()))<<"READ_DESCRIPTOR uses the same name";
        }
    }
}

TEST_F(Core, ScalarGetSetAndCurrentValueRefusals)
{
    for(auto [set,type,offset,width,listoff]:std::vector<std::array<unsigned,5>>{{8,5,74,8,82},{8,6,74,8,82},{20,2,136,4,140},{22,36,70,2,72}}){
        auto&d=desc(type);auto b=target(type,0,std::max(8u,4+width));size_t list=get(d.value+listoff,2);
        std::copy(d.value+list,d.value+list+width,b.begin()+4);
        auto out=ask(set,b);EXPECT_EQ(get(out,42,width),get(b,4,width));
        out=ask(set+1,target(type,0));EXPECT_EQ(get(out,42,width),get(b,4,width));
        auto bad=b;std::fill(bad.begin()+4,bad.end(),0xff);out=ask(set,bad,7);
        EXPECT_EQ(get(out,42,width),get(b,4,width))<<"refused SET reports current value";
        ask(set,Bytes(3),7);ask(set+1,Bytes(3),7);ask(set,target(0,0,std::max(8u,4+width)),11);
        ask(set,target(type,0xffff,std::max(8u,4+width)),2);ask(set+1,target(type,0xffff),2);
    }
    bound=true;ask(8,target(5,0,12),12);bound=false;streaming=true;ask(8,target(6,0,12),12);
}

TEST_F(Core, AcceptedDefaultBecomesAnOverrideAndObservationFailureRefusesSet)
{
    auto &d=desc(6);Bytes p(d.value+74,d.value+82),lat(4),copy(8);
    aecp_value v{AECP_CHANGE_FORMAT,6,0,0};
    EXPECT_FALSE(aecp_value_latch(&a,v,copy.data(),8));
    EXPECT_CALL(mock,Changed(AECP_CHANGE_FORMAT,6,0)).Times(1);
    EXPECT_CALL(mock,Changed(AECP_CHANGE_LATENCY,6,0)).Times(1);
    auto b=target(6,0,12);std::copy(p.begin(),p.end(),b.begin()+4);
    ask(8,b);ask(8,b);
    EXPECT_TRUE(aecp_value_latch(&a,v,copy.data(),8));EXPECT_EQ(copy,p);
    auto out=ask(15,target(6,0));EXPECT_EQ(get(out,62,4),12345u)<<"unoverridden latency comes from its owner";
    b=target(6,0,84);put(b,4,0x20000000,4);ask(14,b);
    out=ask(15,target(6,0));EXPECT_EQ(get(out,62,4),0u)<<"zero is a real accepted override";
    observations=false;ask(8,target(6,0,12),10);ask(6,Bytes(4),10);
}

TEST_F(Core, RestoreValuesValidateAndRollbackWithoutLiveEvents)
{
    EXPECT_CALL(mock,Changed(_,_,_)).Times(0);
    a.open=false;
    std::vector<std::pair<aecp_value,Bytes>> cases;
    cases.push_back({{AECP_CHANGE_CONFIGURATION,0,0,0},Bytes(2)});
    for(auto [kind,type,off,width]:std::vector<std::array<unsigned,4>>{
        {AECP_CHANGE_FORMAT,5,74,8},{AECP_CHANGE_FORMAT,6,74,8},
        {AECP_CHANGE_RATE,2,136,4},{AECP_CHANGE_CLOCK,36,70,2}}){
        auto &d=desc(type);cases.push_back({{aecp_change(kind),uint16_t(type),0,0},Bytes(d.value+off,d.value+off+width)});
    }
    cases.push_back({{AECP_CHANGE_LATENCY,6,0,0},Bytes{0,0,1,2}});
    cases.push_back({{AECP_CHANGE_NAME,0,0,1},Bytes(64,0)});
    for(auto &[ref,value]:cases){
        EXPECT_EQ(aecp_value_restore(&a,ref,value.data(),value.size()),0u);
        Bytes got(value.size());EXPECT_TRUE(aecp_value_latch(&a,ref,got.data(),got.size()));EXPECT_EQ(got,value);
        EXPECT_EQ(aecp_value_restore(&a,ref,value.data(),value.size()-1),7u);
        EXPECT_FALSE(aecp_value_latch(&a,ref,got.data(),got.size()-1));
    }
    Bytes bad(8,0xff);
    for(auto ref:std::vector<aecp_value>{{AECP_CHANGE_FORMAT,5,0,0},{AECP_CHANGE_RATE,2,0,0},
          {AECP_CHANGE_CLOCK,36,0,0},{AECP_CHANGE_CONFIGURATION,0,0,0},{AECP_CHANGE_LATENCY,6,0,0}}){
        unsigned width=ref.kind==AECP_CHANGE_FORMAT?8:ref.kind==AECP_CHANGE_RATE||ref.kind==AECP_CHANGE_LATENCY?4:2;
        EXPECT_EQ(aecp_value_restore(&a,ref,bad.data(),width),7u);
    }
    EXPECT_TRUE(aecp_restore_defaults(&a));
    for(auto &d:descriptors)EXPECT_EQ(Bytes(d.value,d.value+d.length),Bytes(d.defaults,d.defaults+d.length));
    EXPECT_FALSE(aecp_value_latch(&a,{AECP_CHANGE_FORMAT,5,0,0},bad.data(),8));
    a.in_port=true;EXPECT_FALSE(aecp_restore_defaults(&a));
    EXPECT_EQ(aecp_value_restore(&a,cases[0].first,bad.data(),2),10u);
    a.in_port=false;aecp_open(&a);EXPECT_FALSE(aecp_restore_defaults(&a));
    EXPECT_EQ(aecp_value_restore(&a,cases[0].first,bad.data(),2),10u);
}

TEST_F(Core, RestoreMapWholeSetClipAndDefaults)
{
    EXPECT_CALL(mock,Changed(_,_,_)).Times(0);a.open=false;
    std::array<aecp_mapping,8> defaults;
    for(unsigned i=0;i<8;++i)defaults[i]={0,uint16_t(i),uint16_t(i),0};
    auto &m=maps[0];m.defaults=defaults.data();m.default_count=8;
    ASSERT_TRUE(aecp_restore_defaults(&a));ASSERT_EQ(m.count,8u);
    auto bad=defaults;bad[7].stream=0xff00;
    EXPECT_EQ(aecp_map_restore(&a,&m,bad.data(),8),7u);EXPECT_EQ(m.count,8u);
    bad=defaults;bad[7]={0,6,6,1};EXPECT_EQ(aecp_map_restore(&a,&m,bad.data(),8),7u);
    bad=defaults;bad[7]={0,6,0,0};EXPECT_EQ(aecp_map_restore(&a,&m,bad.data(),8),7u);
    ASSERT_EQ(aecp_map_restore(&a,&m,defaults.data(),4),0u);EXPECT_EQ(m.count,4u);
    EXPECT_EQ(aecp_map_restore(&a,&m,nullptr,0),0u);EXPECT_EQ(m.count,0u);
    ASSERT_TRUE(aecp_restore_defaults(&a));
    // A supported synthetic narrow format isolates restore/map ordering.
    auto &d=desc(5);auto raw=Bytes(d.value,d.value+d.length);
    uint64_t narrow=(get(d.value+74,8)&~(uint64_t(1023)<<22))|(uint64_t(4)<<22);
    put(d.value+get(d.value+82,2),narrow,8);Bytes value(8);put(value,0,narrow,8);
    ASSERT_EQ(aecp_value_restore(&a,{AECP_CHANGE_FORMAT,5,0,0},value.data(),8),0u);
    ASSERT_EQ(m.count,8u)<<"restoring a format does not prematurely judge maps";
    ASSERT_EQ(aecp_restore_settle(&a),0u);ASSERT_EQ(m.count,4u);
    for(unsigned i=0;i<4;++i)EXPECT_EQ(m.rows[i].channel,i);
    EXPECT_EQ(get(d.value+74,8),narrow);
    EXPECT_TRUE(aecp_restore_defaults(&a));EXPECT_EQ(m.count,8u);
    EXPECT_EQ(Bytes(d.value,d.value+d.length),raw);
    aecp_open(&a);EXPECT_EQ(aecp_map_restore(&a,&m,nullptr,0),10u);EXPECT_EQ(aecp_restore_settle(&a),10u);
}

TEST_F(Core, ObservationsHaveFullWireForms)
{
    for(unsigned type:{5,6}){
        auto out=ask(15,target(type,0));ASSERT_EQ(out.size(),94u);
        EXPECT_EQ(get(out,42,4),0xff000000u);EXPECT_EQ(get(out,54,8),0x0102030405060708u);
        EXPECT_EQ(get(out,66,6),0x91e0f0000101u);EXPECT_EQ(get(out,74,8),0x8877665544332211u);
        EXPECT_EQ(get(out,82,2),2u);EXPECT_EQ(get(out,86,4),7u);EXPECT_EQ(out[90],100u);
    }
    auto out=ask(39,target(9,0));EXPECT_EQ(out.size(),62u);EXPECT_EQ(get(out,42,8),0x0123456789abcdefu);
    EXPECT_EQ(get(out,50,4),123456u);EXPECT_EQ(get(out,56,2),1u);EXPECT_EQ(get(out,58,4),0x06030002u);
    out=ask(40,Bytes(4));ASSERT_EQ(out.size(),58u);EXPECT_EQ(get(out,40,2),2u);
    EXPECT_EQ(get(out,42,8),0x0123456789abcdefu);EXPECT_EQ(get(out,50,8),0xfedcba9876543210u);
    for(unsigned type:{5,6,9,36}){
        out=ask(41,target(type,0));ASSERT_EQ(out.size(),174u);EXPECT_EQ(get(out,42,4),0xf3fu);
        for(unsigned n=0;n<32;++n)EXPECT_EQ(get(out,46+4*n,4),0x10203000u+n)<<"coherent bank includes every counter";
    }
}

TEST_F(Core, ObservationRefusals)
{
    for(unsigned cmd:{15,39,40,41})ask(cmd,Bytes(3),7);
    for(unsigned cmd:{15,39,41}){ask(cmd,target(0,0),11);ask(cmd,target(cmd==15?5:9,0xffff),2);}
    ask(40,target(0xffff,0),2);
    observations=false;
    for(auto [cmd,type]:std::vector<std::array<unsigned,2>>{{15,5},{39,9},{41,9}})ask(cmd,target(type,0),10);
    ask(40,Bytes(4),10);
}

TEST_F(Core, StreamInfoDirectionFlagsAndLatency)
{
    auto b=target(6,0,84);put(b,4,0x20000000,4);put(b,24,123456,4);
    EXPECT_CALL(mock,Changed(AECP_CHANGE_LATENCY,6,0)).Times(1);
    ask(14,b);ask(14,b);auto out=ask(15,target(6,0));EXPECT_EQ(get(out,62,4),123456u);
    put(b,0,5,2);ask(14,b,11);put(b,0,6,2);put(b,4,0,4);ask(14,b);
    put(b,4,0x20000000,4);put(b,24,0x80000000,4);ask(14,b,7);
    streaming=true;ask(14,b,12);streaming=false;ask(14,Bytes(83),7);put(b,2,65535,2);ask(14,b,2);
}

TEST_F(Core, SetStreamInfoReportsCurrentFieldsOnSuccessAndRefusal)
{
    auto b=target(6,0,84);put(b,4,0x20000000,4);put(b,24,123456,4);
    std::fill(b.begin()+48,b.end(),0x5a);
    auto check=[&](const Bytes &out,unsigned type,uint32_t flags,uint32_t latency){
        EXPECT_EQ(out.size(),122u);
        EXPECT_EQ(get(out,42,4),flags)<<"SET response flags describe current state";
        EXPECT_EQ(get(out,46,8),get(desc(type).value+74,8))<<"SET response uses current format";
        EXPECT_EQ(get(out,54,8),0x0102030405060708ull)<<"SET response uses current ID";
        EXPECT_EQ(get(out,66,6),0x91e0f0000101ull)<<"SET response uses current destination";
        EXPECT_EQ(get(out,82,2),2u)<<"SET response uses current VLAN";
        EXPECT_EQ(get(out,62,4),latency)<<"SET latency follows Milan success and current refusal rules";
        EXPECT_EQ(Bytes(out.begin()+84,out.end()),Bytes(38))<<"SET does not serialize GET extensions or request IP fields";
    };
    check(ask(14,b),6,0xf7000000,123456);
    for(uint32_t flags:{0u,4u,8u,12u,0x20000004u,0x20000008u,0x2000000cu}){
        put(b,24,(flags&0x20000000)?123456:765432,4);
        put(b,4,flags,4);check(ask(14,b),6,(flags&0x20000000)?0xf7000000:0xd7000000,123456);
        EXPECT_EQ(latency[0],123456u)<<"ignored flags and no subcommand preserve latency";
    }
    for(uint32_t flags:{0x80000000u,0x40000000u,0x10000000u,0x08000000u,0x02000000u,
                        0x00800000u,0x00400000u,0x00200000u,0x00100000u,0x00080000u}){
        put(b,4,flags|0x20000000,4);put(b,24,765432,4);
        check(ask(14,b,11),6,0xf7000000,123456);
        EXPECT_EQ(latency[0],123456u)<<"unsupported subcommand is atomic";
    }
    put(b,4,0x20000000,4);put(b,24,0x80000000,4);check(ask(14,b,7),6,0xf7000000,123456);
    streaming=true;check(ask(14,b,12),6,0xf7000000,123456);streaming=false;
    ask(1,Bytes(16),0,CTLR+1);check(ask(14,b,3),6,0xf7000000,123456);
    put(b,0,5,2);check(ask(14,b,11),5,0xff000000,12345);
}

TEST_F(Core, SetStreamInfoWithoutSubcommandPreservesState)
{
    register_controller(CTLR+1,AECP_TEST_INTERFACES-1);
    auto b=target(6,0,84);
    for(bool saved:{false,true}){
        SCOPED_TRACE(saved?"saved latency":"observed latency");
        if(saved){
            EXPECT_CALL(mock,Changed(AECP_CHANGE_LATENCY,6,0)).Times(1);
            put(b,4,0x20000000,4);put(b,24,123456,4);ask(14,b);
            ASSERT_TRUE(testing::Mock::VerifyAndClearExpectations(&mock));
        }
        const auto stored=latency;
        ASSERT_EQ(aecp_overridden(&a,&desc(6),2u),saved);
        EXPECT_CALL(mock,Changed(_,_,_)).Times(0);
        for(uint32_t flags:{0u,4u,8u,12u}){
            SCOPED_TRACE(flags);
            put(b,4,flags,4);put(b,24,765432,4);
            auto out=ask(14,b);
            EXPECT_EQ(get(out,62,4),saved?123456u:12345u)
                <<"no subcommand reports current latency, not requested latency";
            EXPECT_EQ(get(out,42,4)&0x20000000u,0u)<<"latency valid follows the request";
            EXPECT_EQ(latency,stored)<<"no subcommand preserves stored latency";
            EXPECT_EQ(aecp_overridden(&a,&desc(6),2u),saved)
                <<"no subcommand preserves saved override";
            EXPECT_EQ(sent.size(),1u)<<"no subcommand emits no change notification";
        }
        ASSERT_TRUE(testing::Mock::VerifyAndClearExpectations(&mock));
    }
}

// Milan 5.4.2.9 and IEEE 7.4.15.2 apply before subcommand selection.
TEST_F(Core, S1_NoSubcommandSetOnRunningOutputIsRefused)
{
    auto b=target(6,0,84);put(b,4,0x20000000,4);put(b,24,123456,4);ask(14,b);
    const auto stored=latency;
    ASSERT_TRUE(aecp_overridden(&a,&desc(6),2u));
    streaming=true;
    EXPECT_CALL(mock,Changed(_,_,_)).Times(0);
    for(unsigned interface=0;interface<AECP_TEST_INTERFACES;++interface){
        SCOPED_TRACE(interface);
        for(uint32_t flags:{0u,4u,8u,12u}){
            SCOPED_TRACE(flags);
            put(b,4,flags,4);put(b,24,765432,4);
            auto out=ask(14,b,12,CTLR,interface);
            ASSERT_EQ(out.size(),122u);
            EXPECT_EQ(get(out,16,2)>>11,12u)<<"STREAM_IS_RUNNING for a no-sub-command SET";
            EXPECT_EQ(get(out,62,4),123456u)<<"refusal reports current latency";
            EXPECT_EQ(latency,stored)<<"refusal preserves stored latency";
            EXPECT_TRUE(aecp_overridden(&a,&desc(6),2u))<<"refusal preserves saved override";
        }
    }
}

TEST_F(Core, S2_NoSubcommandSetOnInputIsNotSupported)
{
    auto b=target(5,0,84);
    for(unsigned interface=0;interface<AECP_TEST_INTERFACES;++interface){
        SCOPED_TRACE(interface);
        for(uint32_t flags:{0u,4u,8u,12u}){
            SCOPED_TRACE(flags);
            put(b,4,flags,4);put(b,24,765432,4);
            auto out=ask(14,b,11,CTLR,interface);
            ASSERT_EQ(out.size(),122u);
            EXPECT_EQ(get(out,16,2)>>11,11u)
                <<"NOT_SUPPORTED for a no-sub-command SET to a STREAM_INPUT";
        }
    }
}

TEST_F(Core, BackpressureOrdersResponseBeforeNotice)
{
    register_controller(CTLR+1,AECP_TEST_INTERFACES-1);
    room=false;auto b=command(1,Bytes(16));aecp_rx(&a,0,b.data(),b.size());
    sent.clear();EXPECT_TRUE(aecp_poll(&a));EXPECT_TRUE(sent.empty());EXPECT_FALSE(aecp_ready(&a));
    aecp_rx(&a,0,b.data(),b.size());EXPECT_EQ(a.busy_drops,1u);
    room=true;drain();ASSERT_EQ(sent.size(),2u);
    EXPECT_EQ(get(sent[0].second,36,2),1u);EXPECT_EQ(get(sent[1].second,36,2),0x8001u);
    EXPECT_EQ(get(sent[1].second,34,2),0u);EXPECT_EQ(sent[1].first,AECP_TEST_INTERFACES-1u);
    EXPECT_TRUE(aecp_ready(&a));
}

// #665 (IEEE 1722.1-2021 7.5.2; Milan v1.2 5.4.5.1): a notice is built once and goes to every registered
// controller but the one that asked, in registry order, each frame addressed to that controller alone: its MAC, its
// interface's MAC, its entity ID and its own sequence_id, which a notice advances once it is sent; and so do the
// frames of a notice that backpressure stopped partway, once it resumes.
struct Recipient { uint64_t id, mac; unsigned interface; uint16_t sequence; };
static std::vector<Recipient> recipients()
{
    std::vector<Recipient> r{{CTLR+1,CMAC+1,0,0},{CTLR+2,CMAC+2,0,0}};
    if(AECP_TEST_INTERFACES>1){r.push_back({CTLR+3,CMAC+3,1,0});r.push_back({CTLR+4,CMAC+4,1,0});}
    return r;
}
static bool addressed(const Bytes &f,const Recipient &r)
{
    return get(f,0,6)==r.mac&&get(f,6,6)==MAC+r.interface&&get(f,26,8)==r.id&&get(f,34,2)==r.sequence&&
           (f[36]&0x80u)!=0u&&get(f,36,2)==0x8001u;
}

TEST_F(Core, ANoticeIsAddressedToEachRecipientAlone)
{
    auto expected=recipients();
    // the one that asks registers between the others, and one more that then leaves, so the walk passes over the
    // asker and over a freed slot (its registration's words still in place)
    std::vector<Recipient> order{expected[0],{CTLR+9,CMAC+9,0,0},{CTLR,CMAC,0,0}};
    order.insert(order.end(),expected.begin()+1,expected.end());
    for(auto &r:order){auto b=command(36,{},r.id,r.interface);put(b,6,r.mac,6);aecp_rx(&a,r.interface,b.data(),b.size());drain();}
    ask(37,{},0,CTLR+9);
    Bytes unlock(16);put(unlock,0,1,4);
    for(const Bytes &body:{Bytes(16),unlock}){
        ask(1,body);
        ASSERT_EQ(sent.size(),1u+expected.size())<<"the response, then one notice a recipient";
        for(size_t k=0;k<expected.size();++k){
            EXPECT_EQ(sent[1+k].first,expected[k].interface)<<"notice "<<k<<" leaves on its recipient's interface";
            EXPECT_TRUE(addressed(sent[1+k].second,expected[k]))
                <<"notice "<<k<<" carries its recipient's MAC, its interface's, its entity ID and its own sequence";
            ++expected[k].sequence;
        }
    }
    // the third frame refused: the notice owes the rest and, resumed, addresses each as it would have
    unsigned frames=0;
    ON_CALL(mock,Send).WillByDefault([this,&frames](unsigned i,const uint8_t*p,size_t n,uint32_t c){
        if(frames++==2)return false;
        sent.emplace_back(i,Bytes(p,p+n));completions.push_back(c);return true;});
    ask(1,Bytes(16));
    ASSERT_EQ(sent.size(),1u+expected.size())<<"the notice stopped partway is sent whole once it resumes";
    for(size_t k=0;k<expected.size();++k){
        EXPECT_TRUE(sent[1+k].first==expected[k].interface&&addressed(sent[1+k].second,expected[k]))
            <<"resumed notice "<<k<<" carries its recipient's addresses and sequence";
    }
}

namespace {
// A fan port as the mailbox gives one (aecp_mbx.c, #665): a frame is delivered when the call after it commits it, and
// the frame numbered `lose`, counting every frame started, is lost once, which that call reports (AECP_FAN_LOST).
// The frame numbered `refuse` finds no room once, after the one before it is delivered, and with `refuse_end` the
// queue has no room for one completion (each AECP_FAN_REFUSED); `kept` counts the completions kept, one only for a
// walk that reached its last recipient (whole).
struct FanModel {
    std::vector<std::pair<unsigned,Bytes>> *sent=nullptr;
    std::vector<uint32_t> *completions=nullptr;
    unsigned lose=~0u, refuse=~0u, started=0, number=0, interface=0, kept=0;
    bool held=false;
    bool refuse_end=false;
    Bytes frame;
    aecp_fan commit() {
        if(!held)return AECP_FAN_TAKEN;
        held=false;
        if(number==lose){lose=~0u;return AECP_FAN_LOST;}
        sent->emplace_back(interface,frame);return AECP_FAN_TAKEN;
    }
    aecp_fan fan(unsigned i,const uint8_t *p,size_t n) {
        const aecp_fan before=commit();
        if(before!=AECP_FAN_TAKEN)return before;
        if(started==refuse){refuse=~0u;return AECP_FAN_REFUSED;}
        held=true;interface=i;frame.assign(p,p+n);number=started++;return AECP_FAN_TAKEN;
    }
    aecp_fan end(uint32_t cookie,bool whole) {
        const aecp_fan last=commit();
        if(last!=AECP_FAN_TAKEN||!whole)return last;
        if(refuse_end){refuse_end=false;return AECP_FAN_REFUSED;}
        completions->push_back(cookie);++kept;
        return last;
    }
};
FanModel fan_model;
}

// #665 (IEEE 1722.1-2021 7.5.2; Milan v1.2 5.4.5.1): a frame of a notice that the fan port reports lost, by the fan
// after it or by fan_end for the last, is sent again to its recipient at the sequence_id it did not have, so each
// registered controller has the notice once, in registry order.
TEST_F(Core, ANoticeWhoseFrameWasLostSendsItToItsRecipientAgain)
{
    std::vector<Recipient> expected{{CTLR+1,CMAC+1,0,0},{CTLR+2,CMAC+2,0,0},{CTLR+5,CMAC+5,0,0}};
    std::vector<Recipient> order{expected[0],{CTLR,CMAC,0,0},expected[1],expected[2]};
    for(auto &r:order){auto b=command(36,{},r.id,r.interface);put(b,6,r.mac,6);aecp_rx(&a,r.interface,b.data(),b.size());drain();}
    fan_model=FanModel{};fan_model.sent=&sent;fan_model.completions=&completions;
    ports.fan=[](void*,unsigned i,const uint8_t*p,size_t n){return fan_model.fan(i,p,n);};
    ports.fan_end=[](void*,uint32_t c,bool whole){return fan_model.end(c,whole);};
    // a lock's notice with its second frame lost, which the third's fan reports, then the unlock's with its last,
    // which fan_end reports
    Bytes unlock(16);put(unlock,0,1,4);
    for(unsigned lose:{1u,2u}){
        fan_model.started=0;fan_model.kept=0;fan_model.lose=lose;
        ask(1,lose==1u?Bytes(16):unlock);
        ASSERT_EQ(sent.size(),1u+expected.size())
            <<"the notice whose frame "<<lose<<" was lost is delivered once to each recipient, in order";
        EXPECT_EQ(fan_model.kept,1u)<<"the notice whose frame "<<lose<<" was lost keeps no completion for the walk "
            "left owed and one when its resumed walk ends";
        for(size_t k=0;k<expected.size();++k){
            EXPECT_TRUE(sent[1+k].first==expected[k].interface&&addressed(sent[1+k].second,expected[k]))
                <<"notice "<<k<<" after frame "<<lose<<" was lost carries its recipient's addresses and sequence";
            ++expected[k].sequence;
        }
    }
    ports.fan=nullptr;ports.fan_end=nullptr;
}

// (a), #894: a notice longer than a slot waits in the response buffer behind the queue. The poll that sends the queue's
// last notice reports the longer one still owed, so the loop does not sleep on it and that poll runs nothing after its
// send: a lock expiry falling due then, which would clear the owed notice and rewrite the response buffer, waits until
// the longer notice is sent, whole.
TEST_F(Queued, AfterTheQueuesLastNoticeTheLongerOneIsStillOwed)
{
    register_controller(CTLR);register_controller(CTLR+1);register_controller(CTLR+2);
    ask(1,Bytes(16),0,CTLR);ASSERT_TRUE(a.locked)<<"(the lock's expiry falls due at sixty seconds)";
    sent.clear();
    set_name(CTLR,0x41);
    auto b=command(44,mappings(64),CTLR);aecp_rx(&a,0,b.data(),b.size());
    ASSERT_TRUE(a.notify&&a.owed_count==1u)<<"(the mappings' notice waits in the response buffer behind the queue)";
    ms=60000;
    EXPECT_TRUE(aecp_poll(&a))<<"the poll that sends the queue's last notice reports the longer one still owed";
    EXPECT_EQ(a.owed_count,0u);
    EXPECT_TRUE(a.locked&&a.notify)<<"and runs no lock expiry beside it";
    drain();
    std::vector<unsigned> order;
    for(auto &s:sent) if(notice(s.second)) order.push_back(unsigned(get(s.second,36,2)&0x7fffu));
    EXPECT_EQ(order,(std::vector<unsigned>{16u,16u,44u,44u,1u,1u,1u}))
        <<"the queue's notice, the longer one, then the lock's expiry to every controller";
    const auto response=std::find_if(sent.begin(),sent.end(),
                                     [](auto &s){return !notice(s.second)&&get(s.second,36,2)==44u;});
    ASSERT_NE(response,sent.end());
    for(auto &s:sent){
        if(notice(s.second)&&(get(s.second,36,2)&0x7fffu)==44u){
            EXPECT_EQ(Bytes(s.second.begin()+38,s.second.end()),
                      Bytes(response->second.begin()+38,response->second.end()))<<"the longer notice whole";
        }
    }
    EXPECT_FALSE(a.locked);
}

// (a), #894: with the fan port, a queued notice beside a longer one in the response buffer goes frame by frame, since
// the fan port's frames alternate with that buffer, which holds the longer notice; that one, past a slot and so past
// AECP_FAN_BYTES, goes frame by frame after it, to each recipient in order, its bytes whole.
TEST_F(Queued, BesideALongerNoticeTheQueuesGoesFrameByFrame)
{
    register_controller(CTLR);register_controller(CTLR+1);register_controller(CTLR+2);
    sent.clear();
    set_name(CTLR,0x41);
    auto b=command(44,mappings(64),CTLR+1);aecp_rx(&a,0,b.data(),b.size());
    fan_model=FanModel{};fan_model.sent=&sent;fan_model.completions=&completions;
    ports.fan=[](void*,unsigned i,const uint8_t*p,size_t n){return fan_model.fan(i,p,n);};
    ports.fan_end=[](void*,uint32_t c,bool whole){return fan_model.end(c,whole);};
    drain();
    std::vector<unsigned> order;
    for(auto &s:sent) if(notice(s.second)) order.push_back(unsigned(get(s.second,36,2)&0x7fffu));
    EXPECT_EQ(order,(std::vector<unsigned>{16u,16u,44u,44u}))<<"(a) the queue's notice to each recipient, then the long one";
    EXPECT_EQ(fan_model.started,0u)
        <<"the queue's frame by frame beside the held notice, and the long one past the fan's";
    const auto response=std::find_if(sent.begin(),sent.end(),
                                     [](auto &s){return !notice(s.second)&&get(s.second,36,2)==44u;});
    ASSERT_NE(response,sent.end());
    for(auto &s:sent){
        if(notice(s.second)&&(get(s.second,36,2)&0x7fffu)==44u){
            EXPECT_EQ(Bytes(s.second.begin()+38,s.second.end()),
                      Bytes(response->second.begin()+38,response->second.end()))<<"the held notice's bytes whole";
        }
    }
    ports.fan=nullptr;ports.fan_end=nullptr;
}

// #665 (IEEE 1722.1-2021 7.5.2; Milan v1.2 5.4.5.1): a refusal is not a loss. AECP_FAN_REFUSED means the frame before
// it was delivered: a ring with no room for a frame resumes the notice at that frame's recipient, and a queue with no
// room for the completion leaves it owed past its last recipient, so no recipient has the notice twice, each at its
// own sequence_id, and the notice keeps one completion.
TEST_F(Core, ARefusedFrameIsSentToItsRecipientAndNoOneElseAgain)
{
    std::vector<Recipient> expected{{CTLR+1,CMAC+1,0,0},{CTLR+2,CMAC+2,0,0},{CTLR+5,CMAC+5,0,0}};
    std::vector<Recipient> order{expected[0],{CTLR,CMAC,0,0},expected[1],expected[2]};
    for(auto &r:order){auto b=command(36,{},r.id,r.interface);put(b,6,r.mac,6);aecp_rx(&a,r.interface,b.data(),b.size());drain();}
    fan_model=FanModel{};fan_model.sent=&sent;fan_model.completions=&completions;
    ports.fan=[](void*,unsigned i,const uint8_t*p,size_t n){return fan_model.fan(i,p,n);};
    ports.fan_end=[](void*,uint32_t c,bool whole){return fan_model.end(c,whole);};
    // a lock's notice whose second frame finds no room after the first was delivered, then the unlock's whose
    // completion finds the queue full after its last frame was delivered
    Bytes unlock(16);put(unlock,0,1,4);
    for(const bool at_end:{false,true}){
        const char *what=at_end?"a full completion queue":"a ring full at its second frame";
        fan_model.started=0;fan_model.kept=0;fan_model.refuse=at_end?~0u:1u;fan_model.refuse_end=at_end;
        ask(1,at_end?unlock:Bytes(16));
        ASSERT_EQ(sent.size(),1u+expected.size())<<"the notice refused by "<<what<<" is delivered once to each "
            "recipient, in order";
        for(size_t k=0;k<expected.size();++k){
            EXPECT_TRUE(sent[1+k].first==expected[k].interface&&addressed(sent[1+k].second,expected[k]))
                <<"notice "<<k<<" refused by "<<what<<" carries its recipient's addresses and sequence";
            ++expected[k].sequence;
        }
        EXPECT_EQ(fan_model.kept,1u)<<"the notice refused by "<<what<<" keeps one completion";
    }
    ports.fan=nullptr;ports.fan_end=nullptr;
}

TEST_F(Core, StartIsDeferredAndHasFailureDeadline)
{
    auto b=command(34,target(5,0));
    EXPECT_CALL(mock,Start(0,true)).Times(1);
    EXPECT_CALL(mock,Start(0,false)).Times(1);
    aecp_rx(&a,0,b.data(),b.size());EXPECT_TRUE(aecp_poll(&a));EXPECT_TRUE(sent.empty());
    aecp_start_done(&a,true,true);drain();ASSERT_EQ(sent.size(),1u);EXPECT_EQ(get(sent[0].second,16,2)>>11,0u);
    b=command(35,target(5,0));sent.clear();aecp_rx(&a,0,b.data(),b.size());ms=7;drain();
    EXPECT_TRUE(sent.empty());ms=8;drain();
    ASSERT_EQ(sent.size(),1u);EXPECT_EQ(get(sent[0].second,16,2)>>11,10u);
    aecp_start_done(&a,true,true);EXPECT_FALSE(a.start_pending);
    ask(34,target(6,0),11);ask(35,Bytes(3),7);ask(34,target(5,0xffff),2);
}

TEST_F(Core, DynamicInfoWhitelistAndIndependentResults)
{
    Bytes b;for(auto [cmd,type]:std::vector<std::array<unsigned,2>>{{9,5},{41,9},{11,0}}){
        size_t at=b.size();b.resize(at+12);put(b,at,4,2);put(b,at+6,cmd,2);put(b,at+8,type,2);
    }
    auto out=ask(75,b);EXPECT_EQ(get(out,38,2),12u);EXPECT_EQ(get(out,58,2),136u);
    EXPECT_EQ(out[206],11u)<<"allowed but unsupported member gets per-record NOT_SUPPORTED";
    auto bad=b;put(bad,6,39,2);ask(75,bad,7);ask(75,Bytes(7),7);ask(75,Bytes(513),7);
    bad=b;put(bad,0,65535,2);ask(75,bad,7);
}

TEST_F(Core, RegistryCapacityInterfaceKeysAndLiveness)
{
    for(unsigned i=0;i<AECP_TEST_INTERFACES;++i)
        for(unsigned n=0;n<16;++n)register_controller(CTLR+n,i);
    ask(36,{},8,CTLR+16);ask(36,{},0,CTLR);ask(37,{},0,CTLR);ask(37,{},0,CTLR);
    register_controller(CTLR+16);sent.clear();ms=42345;drain();
    EXPECT_EQ(sent.size(),16u*AECP_TEST_INTERFACES)<<"each registered interface entry gets a probe";
    for(auto&[i,p]:sent){EXPECT_EQ(get(p,36,2),3u);EXPECT_EQ(p[15],0u);EXPECT_EQ(get(p,26,8),ENTITY);}
    sent.clear();ms+=250;drain();EXPECT_EQ(sent.size(),16u*AECP_TEST_INTERFACES);
    sent.clear();ms+=250;drain();EXPECT_EQ(sent.size(),16u*AECP_TEST_INTERFACES);
    for(auto&[i,p]:sent){(void)i;EXPECT_EQ(get(p,36,2),0x8025u);}
}

TEST_F(Core, ConfigurationAndLockedSetRefusals)
{
    auto out=ask(7);EXPECT_EQ(get(out,40,2),0u);
    ask(6,Bytes(3),7);auto b=Bytes(4);put(b,2,1,2);ask(6,b,2);
    bound=true;ask(6,b,12);bound=false;streaming=true;ask(6,b,12);streaming=false;
    ask(1,Bytes(16));ask(6,b,3,CTLR+1);
    for(auto [cmd,type,size]:std::vector<std::array<unsigned,3>>{{8,5,12},{20,2,8},{22,36,8},{14,6,84},{24,26,5},{34,5,4}})
        ask(cmd,target(type,0,size),3,CTLR+1);
    auto name=target(5,0,72);ask(16,name,3,CTLR+1);
    a.locked=false;model.configurations=2;ask(6,b);out=ask(7);EXPECT_EQ(get(out,40,2),1u);
    EXPECT_EQ(get(desc(0).value+310,2),1u)<<"configuration agrees with ENTITY descriptor";
    ask(6,b); // identical accepted value creates no additional state change
}

// The running check observes every stream of the configuration in force, each briefly: bound and running are all
// it uses, so a port reading words for the rest reads one (#894; Milan v1.2 5.4.2.5). A read that reports a
// stream's fields is whole.
TEST_F(Core, TheRunningCheckObservesEveryStreamBriefly)
{
    size_t streams=0;
    for(auto &d:descriptors)if((d.type==5||d.type==6)&&d.configuration==a.configuration)++streams;
    ASSERT_GT(streams,0u);
    briefs.clear();ask(6,Bytes(4));
    EXPECT_EQ(briefs,std::vector<bool>(streams,true))<<"SET_CONFIGURATION observes every stream, briefly";
    auto b=target(6,0,12);put(b,4,get(desc(6).defaults+74,8),8);
    briefs.clear();ask(8,b);ASSERT_FALSE(briefs.empty());
    EXPECT_TRUE(briefs.front())<<"SET_STREAM_FORMAT's running check is brief";
    briefs.clear();ask(15,target(6,0));
    EXPECT_EQ(briefs,std::vector<bool>{false})<<"GET_STREAM_INFO reads the stream whole";
    // #943: an output map edit's check of its stream is a running check too (aecp_maps.c, idle)
    auto map=target(15,0,16);put(map,4,1,2);put(map,10,1,2);put(map,12,1,2);
    briefs.clear();ask(44,map);ASSERT_FALSE(briefs.empty());
    EXPECT_EQ(briefs,std::vector<bool>(briefs.size(),true))<<"an output map edit's running check is brief";
}

// SET_CONFIGURATION's change names whether its index moved, which the face's stream entries follow; its notify
// rule is unchanged: the index in force notes its override's first SET alone (#894; aecp.h, changed).
TEST_F(Core, AConfigurationChangeNamesWhetherItsIndexMoved)
{
    model.configurations=2;
    {
        testing::InSequence order;
        EXPECT_CALL(mock,Changed(AECP_CHANGE_CONFIGURATION,0,0)).Times(1);
        EXPECT_CALL(mock,Changed(AECP_CHANGE_CONFIGURATION,0,1)).Times(2);
    }
    Bytes b(4);ask(6,b);ask(6,b);put(b,2,1,2);ask(6,b);ask(6,b);put(b,2,0,2);ask(6,b);
    EXPECT_EQ(a.configuration,0u);
}

TEST_F(Core, NameRefusalsAndNoOp)
{
    ask(16,Bytes(71),7);ask(17,Bytes(7),7);
    auto b=target(5,0,72);put(b,6,1,2);ask(16,b,7);put(b,6,0,2);
    put(b,2,65535,2);ask(16,b,2);put(b,2,0,2);put(b,4,1,2);ask(16,b,7);
    put(b,0,0,2);put(b,4,2,2);ask(16,b,7);put(b,0,14,2);put(b,4,0,2);ask(16,b,7);
    put(b,0,5,2);ask(16,b);ask(16,b);
    desc(5).length=60;ask(16,b,7);
}

TEST_F(Core, IdentifyCurrentValueAndRefusals)
{
    auto b=target(26,0,5);b[4]=255;
    EXPECT_CALL(mock,Changed(AECP_CHANGE_IDENTIFY,26,0)).Times(2);
    auto out=ask(24,b);EXPECT_EQ(out[42],255);EXPECT_EQ(desc(26).value[108],255);
    ask(24,b);out=ask(25,target(26,0));EXPECT_EQ(out[42],255);
    b[4]=1;out=ask(24,b,7);EXPECT_EQ(out[42],255);b[4]=0;ask(24,b);
    ask(24,Bytes(4),7);ask(25,Bytes(3),7);ask(25,target(0,0),11);ask(25,target(26,65535),2);
    desc(26).value[82]^=1;ask(25,target(26,0),11);desc(26).length=108;ask(25,target(26,0),11);
}

// A local Identify toggle (aecp_identify_toggle; IEEE 1722.1-2021 7.3.4, 7.5.2; Milan v1.2 5.3.12, 5.4.5.2) changes
// CONTROL_IDENTIFY and sends its unsolicited SET_CONTROL to every registered controller, with no solicited response.
// It is not a controller's command, so another controller's lock does not refuse it; it waits while the core is busy
// or the platform has not applied a change, and takes one change at a time.
TEST_F(Core, ALocalIdentifyToggleNotifiesEveryRegisteredController)
{
    register_controller(CTLR);register_controller(CTLR+1);
    auto notices=[this](unsigned value){
        std::vector<uint64_t> to;
        for(auto &f:sent){
            if(get(f.second,0,6)==AECP_IDENTIFY_MAC)continue; // a press's identification notifications, tested below
            if(get(f.second,36,2)!=0x8018u||get(f.second,38,2)!=26u||f.second[42]!=value)return std::vector<uint64_t>{};
            to.push_back(get(f.second,26,8));
        }
        std::sort(to.begin(),to.end());return to;
    };
    const std::vector<uint64_t> both={CTLR,CTLR+1};
    sent.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_TRUE(a.identify==255u&&desc(26).value[108]==255u)<<"the toggle sets CONTROL_IDENTIFY";
    EXPECT_EQ(notices(255),both)<<"the toggle's SET_CONTROL reaches every registered controller once, and nothing else";
    sent.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_EQ(a.identify,0u);EXPECT_EQ(notices(0),both)<<"a second toggle clears it, notified the same way";
    EXPECT_FALSE(aecp_identify_toggle(&a,99))<<"no IDENTIFY control at that index";
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    EXPECT_FALSE(aecp_identify_toggle(&a,0))<<"the toggle waits while the platform has not applied a change";
    ON_CALL(mock,Applied).WillByDefault(Return(true));
    a.locked=true;a.lock_owner=CTLR+1;a.lock_deadline=ms+100000;
    sent.clear();EXPECT_TRUE(aecp_identify_toggle(&a,0))<<"another controller's lock does not refuse a local toggle";
    drain();EXPECT_EQ(notices(255),both);
    a.locked=false;
    room=false;ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_FALSE(aecp_identify_toggle(&a,0))<<"one local change at a time while its notices wait for the egress";
    room=true;sent.clear();drain();
    EXPECT_EQ(notices(0),both)<<"the waiting notices go once the egress has room";
    for(bool *pending:{&a.waiting,&a.start_pending,&a.unlocked}){
        *pending=true;
        EXPECT_FALSE(aecp_identify_toggle(&a,0))<<"another platform change retains its apply slot";
        *pending=false;
    }
    desc(26).value[82]^=1;
    EXPECT_FALSE(aecp_identify_toggle(&a,0))<<"a different control type cannot be toggled as IDENTIFY";
}

TEST_F(Core, ALocalIdentifyChangeThatNeverAppliesReleasesTheCore)
{
    register_controller(CTLR);
    put(desc(26).value+90,500000u,4);
    std::vector<unsigned> face_values;
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){
        face_values.push_back(a.identify);
    });
    sent.clear();
    ASSERT_TRUE(aecp_identify_toggle(&a,0));
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    ms+=AECP_WAIT_MS-1;
    drain();
    EXPECT_TRUE(sent.empty())<<"no local notice before the face commits";
    EXPECT_FALSE(aecp_ready(&a))<<"the local change keeps its slot until the deadline";
    ++ms;
    drain();
    ASSERT_TRUE(aecp_ready(&a))<<"a face timeout releases the local notice slot";
    EXPECT_EQ(face_values,(std::vector<unsigned>{255,0}))<<"the face receives the value in force";
    EXPECT_EQ(desc(26).value[108],0u);
    EXPECT_FALSE(a.identify_timer.armed);
    EXPECT_TRUE(sent.empty())<<"a failed press sends no unsolicited frames";
    EXPECT_EQ(ask(25,target(26,0))[42],0u)<<"GET_CONTROL answers while the face is still unavailable";

#ifdef CTRL_IDENTIFY_BUTTON
    for(unsigned interval:{AECP_IDENTIFY_COPY_MS,AECP_IDENTIFY_REPEAT_MS}){
        sent.clear();
        ms+=interval;
        drain();
        EXPECT_TRUE(sent.empty())<<"a press that never applied starts no identification copies";
    }
#endif

    // The timer port must retain whichever of the lock and the local apply is due first.
    ON_CALL(mock,Applied).WillByDefault(Return(true));
    uint32_t armed_at=0;
    ON_CALL(mock,Timer).WillByDefault([&](bool armed,uint32_t at){if(armed)armed_at=at;});
    a.locked=true;
    for(unsigned lock_ms:{25u,250u}){
        a.lock_deadline=ms+lock_ms;
        ASSERT_TRUE(aecp_identify_toggle(&a,0));
        EXPECT_EQ(armed_at,ms+std::min(lock_ms,AECP_WAIT_MS));
        drain();
    }
    a.locked=false;

    // A clear can time out too. Its rollback restores the original expiry,
    // which retries one tick later while the face still refuses a new write.
    ON_CALL(mock,Applied).WillByDefault(Return(true));
    auto on=target(26,0,5);on[4]=255;
    ask(24,on);
    uint32_t expiry=ms+500;
    ASSERT_TRUE(aecp_identify_toggle(&a,0));
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    ms+=AECP_WAIT_MS;
    drain();
    EXPECT_EQ(a.identify,255u);
    EXPECT_EQ(desc(26).value[108],255u);
    EXPECT_TRUE(a.identify_timer.armed);
    EXPECT_EQ(a.identify_timer.deadline,expiry);
    ms=expiry;
    drain();
    EXPECT_EQ(a.identify_timer.deadline,ms+1);
    ON_CALL(mock,Applied).WillByDefault(Return(true));
    ++ms;
    drain();
    EXPECT_EQ(a.identify,0u);
}

// The IDENTIFY expires at the control's advertised reset_time (IEEE 1722.1-2021 7.2.22: microseconds, rounded up to
// the core's millisecond clock): the core clears it as a local toggle does and asks the platform's timer for the
// deadline. A reset_time of 0, or a SET_CONTROL to 0, arms no expiry; a change that waits undone arms none either.
TEST_F(Core, TheIdentifyExpiresAtItsAdvertisedResetTime)
{
    std::vector<uint32_t> timers;
    ON_CALL(mock,Timer).WillByDefault([&](bool on,uint32_t at){if(on)timers.push_back(at);});
    register_controller(CTLR+1);
    auto on=target(26,0,5);on[4]=255;auto off=on;off[4]=0;
    put(desc(26).value+90,2500000u,4);ms=1000;timers.clear();
    ask(24,on);ASSERT_EQ(a.identify,255u);
    EXPECT_TRUE(std::find(timers.begin(),timers.end(),3500u)!=timers.end())
        <<"the platform's timer is asked for the IDENTIFY's expiry";
    a.locked=true;
    a.lock_deadline=3000;
    drain();EXPECT_EQ(timers.back(),3000u)<<"the earlier lock timer retains priority";
    a.lock_deadline=4000;
    drain();EXPECT_EQ(timers.back(),3500u)<<"the earlier IDENTIFY expiry retains priority";
    a.locked=false;
    ms=3499;drain();EXPECT_EQ(a.identify,255u)<<"not before its reset_time";
    ms=3500;sent.clear();drain();EXPECT_EQ(a.identify,0u)<<"the IDENTIFY clears at its reset_time";
    EXPECT_TRUE(std::any_of(sent.begin(),sent.end(),[](auto &f){
        return get(f.second,36,2)==0x8018u&&get(f.second,26,8)==CTLR+1&&f.second[42]==0u;}))
        <<"its expiry is notified to the registered controllers";
    put(desc(26).value+90,1500u,4);ms=5000;
    ask(24,on);ms=5001;drain();EXPECT_EQ(a.identify,255u)<<"1500 us rounds up to 2 ms";
    ms=5002;drain();EXPECT_EQ(a.identify,0u)<<"and expires at 2 ms";
    put(desc(26).value+90,0u,4);ask(24,on);ms+=1000000;drain();
    EXPECT_EQ(a.identify,255u)<<"a reset_time of 0 arms no expiry";
    put(desc(26).value+90,2500000u,4);ask(24,off);ask(24,on);ask(24,off);ms+=3000;drain();
    EXPECT_FALSE(a.identify_timer.armed)<<"a SET_CONTROL to 0 disarms the expiry";
    // taken, then not applied by the platform: it waits undone (as AChangeThePlatformHasNotAppliedWaitsUndone...)
    bool face=true;
    ON_CALL(mock,Applied).WillByDefault([&]{return face;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change,uint16_t,uint16_t){face=false;});
    ask(24,on,AECP_IN_PROGRESS);
    EXPECT_FALSE(a.identify_timer.armed)<<"a change that waits undone arms no expiry";
}

#ifdef CTRL_IDENTIFY_BUTTON
// A press that sets IDENTIFY starts its identification notifications (IEEE 1722.1-2021 7.4.39, 7.5.1; Milan v1.2
// 5.4.5.4): AEM unsolicited IDENTIFY_NOTIFICATION responses to the Identification Notifications address (Table B.1)
// with the controller_entity_id of Table 7-180, the pressed IDENTIFY control as their descriptor, on every interface,
// after the press's SET_CONTROL notices. txIdentify sends three copies 150 ms apart with one identifySequenceID, which
// starts at 0 and counts up by one for each three, and the next three follow 1 s after the last (Figure 7-142), each
// copy at the platform's timer. Once IDENTIFY clears, by a press or a controller, the three under way end and no more
// start; a controller's SET_CONTROL is no press and starts none.
TEST_F(Core, APressThatSetsIdentifySendsIdentifyNotifications)
{
    std::vector<uint32_t> timers;
    ON_CALL(mock,Timer).WillByDefault([&](bool on,uint32_t at){if(on)timers.push_back(at);});
    register_controller(CTLR);
    //! the sequence_ids of the identification notifications sent since `sent` was cleared, each frame checked
    auto notes=[&]{
        std::vector<unsigned> ids;
        for(auto &[i,f]:sent){
            if(get(f,0,6)!=0x91e0f0010001ull)continue;
            EXPECT_EQ(f.size(),42u)<<"an IDENTIFY_NOTIFICATION carries a descriptor_type and index (Figure 7-61)";
            EXPECT_EQ(get(f,6,6),a.cfg.mac[i])<<"each interface sends its own copy";
            EXPECT_EQ(f[15],1u)<<"an AEM_RESPONSE";
            EXPECT_EQ(get(f,16,2),16u)<<"SUCCESS, control_data_length 16";
            EXPECT_EQ(get(f,18,8),a.cfg.entity_id)<<"the entity's target_entity_id";
            EXPECT_EQ(get(f,26,8),0x90e0f0fffe010001ull)<<"the controller_entity_id of Table 7-180";
            EXPECT_EQ(get(f,36,2),0x8026u)<<"u set, IDENTIFY_NOTIFICATION";
            EXPECT_EQ(get(f,38,2),26u)<<"descriptor_type CONTROL";
            EXPECT_EQ(get(f,40,2),0u)<<"the pressed IDENTIFY control's index";
            ids.push_back(unsigned(get(f,34,2)));
        }
        return ids;
    };
    auto at=[&](uint32_t t){ms=t;sent.clear();drain();return notes();};
    auto copy=[&](unsigned id){return std::vector<unsigned>(a.cfg.interfaces,id);};
    const std::vector<unsigned> none;
    ms=1000;sent.clear();timers.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_EQ(notes(),copy(0))<<"the press sends a first copy on every interface, identifySequenceID 0";
    ASSERT_FALSE(sent.empty());
    EXPECT_EQ(get(sent.front().second,36,2),0x8018u)<<"after the press's SET_CONTROL notices";
    EXPECT_TRUE(std::find(timers.begin(),timers.end(),1150u)!=timers.end())
        <<"the platform's timer is asked for the next copy";
    a.locked=true;a.lock_deadline=1130;
    drain();EXPECT_EQ(timers.back(),1130u)<<"an earlier lock expiry precedes the next identification copy";
    a.locked=false;
    EXPECT_EQ(at(1149),none)<<"no copy before 150 ms";
    EXPECT_EQ(at(1150),copy(0))<<"three copies 150 ms apart share identifySequenceID";
    EXPECT_EQ(at(1300),copy(0))<<"three copies 150 ms apart share identifySequenceID";
    EXPECT_EQ(at(1450),none)<<"three copies, then 1 s";
    ASSERT_TRUE(aecp_identify_toggle(&a,0));
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    EXPECT_EQ(at(1450+AECP_WAIT_MS),none);
    EXPECT_EQ(a.identify,255u)<<"the timed-out clear restores the value that started this series";
    EXPECT_TRUE(sent.empty())<<"the failed clear sends no unsolicited SET_CONTROL";
    ON_CALL(mock,Applied).WillByDefault(Return(true));
    EXPECT_EQ(at(2299),none)<<"three copies, then 1 s";
    EXPECT_EQ(at(2300),copy(1))<<"a failed clear preserves the next group and its incremented identifySequenceID";
    sent.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_EQ(notes(),none)<<"a press that clears IDENTIFY sends none";
    EXPECT_EQ(at(2450),copy(1))<<"the three under way end, as txIdentify sends three";
    EXPECT_EQ(at(2600),copy(1))<<"the three under way end, as txIdentify sends three";
    EXPECT_EQ(at(3600),none)<<"no more start once IDENTIFY clears";
    EXPECT_EQ(at(9000),none)<<"no more start once IDENTIFY clears";
    auto on=target(26,0,5);on[4]=255;auto off=on;off[4]=0;
    ask(24,on);EXPECT_EQ(at(12000),none)<<"a controller's SET_CONTROL is no press";
    ask(24,off);ms=13000;sent.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_EQ(notes(),copy(2))<<"identifySequenceID counts on from power up";
    at(13150);at(13300);ms=13500;ask(24,off);
    EXPECT_EQ(at(14300),none)<<"a controller clearing IDENTIFY ends them";
}
#else
// Without an identify button (every FPGA image) a toggle still sets and clears IDENTIFY with its SET_CONTROL notices,
// but sends no IDENTIFY_NOTIFICATION and asks the platform's timer for no copy.
TEST_F(Core, WithoutAButtonAToggleSendsNoIdentifyNotifications)
{
    std::vector<uint32_t> timers;
    ON_CALL(mock,Timer).WillByDefault([&](bool on,uint32_t at){if(on)timers.push_back(at);});
    register_controller(CTLR);
    auto notes=[&]{
        unsigned n=0;
        for(auto &[i,f]:sent)n+=get(f,0,6)==AECP_IDENTIFY_MAC;
        return n;
    };
    ms=1000;sent.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_EQ(desc(26).value[108],255u)<<"the toggle sets IDENTIFY";
    ASSERT_FALSE(sent.empty())<<"the toggle's SET_CONTROL notices";
    EXPECT_EQ(notes(),0u)<<"no IDENTIFY_NOTIFICATION without a button";
    for(uint32_t t:{1150u,1300u,2300u,5000u}){
        ms=t;sent.clear();drain();
        EXPECT_EQ(notes(),0u)<<"none later either";
    }
    EXPECT_TRUE(std::find(timers.begin(),timers.end(),1150u)==timers.end())<<"no copy's timer";
    ms=6000;sent.clear();ASSERT_TRUE(aecp_identify_toggle(&a,0));drain();
    EXPECT_EQ(desc(26).value[108],0u)<<"the toggle clears IDENTIFY";
    EXPECT_EQ(notes(),0u);
}
#endif

TEST_F(Core, ChangedScalarValuesAndDamagedLists)
{
    auto b=target(5,0,12);auto&d=desc(5);size_t off=get(d.value+82,2);
    // The second advertised entry sets the AAF "up to" bit (IEEE 7.3.3),
    // describing a range. It is not itself a concrete stream format.
    std::copy(d.value+off+8,d.value+off+16,b.begin()+4);ask(8,b,7);
    uint64_t narrow=(get(d.value+74,8)&~(uint64_t(1023)<<22))|(uint64_t(4)<<22);
    put(b,4,narrow,8);ask(8,b);EXPECT_EQ(get(d.value+74,8),narrow);
    ask(22,target(36,0,6),7); // IEEE 7.4.23.1 reserved halfword is mandatory
    auto clock=target(36,0,8);put(clock,4,1,2);ask(22,clock);EXPECT_EQ(get(desc(36).value+70,2),1u);
    auto rate=target(2,0,8);put(rate,4,48000,4);put(desc(2).value+136,44100,4);ask(20,rate);
    for(unsigned type:{5,2,36}){
        auto&row=desc(type);unsigned cmd=type==5?8:type==2?20:22, width=type==5?8:type==2?4:2;
        auto input=target(type,0,std::max(8u,4+width));size_t original=row.length;row.length=4;ask(cmd,input,10);row.length=original;
        unsigned at=type==5?82:type==2?140:72;uint64_t old=get(row.value+at,4);
        put(row.value+at,65535,2);ask(cmd,input,10);put(row.value+at,old,4);
        put(row.value+at+2,65535,2);ask(cmd,input,10);put(row.value+at,old,4);
    }
}

TEST_F(Core, DynamicInfoSkipsOverflowAndKeepsLaterRecords)
{
    Bytes b;
    for(unsigned cmd:{41,41,41,41,7,11,13,19,21,23,29,72,74}){
        size_t at=b.size();b.resize(at+12);put(b,at,4,2);put(b,at+6,cmd,2);put(b,at+8,9,2);
    }
    auto out=ask(75,b);EXPECT_LE(out.size(),550u); // cdl <= 524
    bool configuration=false;for(size_t at=38;at<out.size();at+=8+get(out,at,2))configuration|=get(out,at+6,2)==7;
    EXPECT_TRUE(configuration)<<"oversized element is omitted while later smaller element is returned";
    b=Bytes(12);put(b,0,4,2);put(b,6,9,2);put(b,8,5,2);b[4]=1;
    out=ask(75,b);EXPECT_EQ(out[42],7u)<<"non-success command status is an element error";
}

TEST_F(Core, MapsAreAtomicAndPaginated)
{
    auto map=[](unsigned type,std::initializer_list<aecp_mapping> rows){
        Bytes b=target(type,0,8+8*rows.size());put(b,4,rows.size(),2);size_t at=8;
        for(auto&r:rows){put(b,at,r.stream,2);put(b,at+2,r.channel,2);put(b,at+4,r.cluster,2);put(b,at+6,r.cluster_channel,2);at+=8;}return b;
    };
    for(unsigned type:{14,15}){
        auto b=map(type,{{0,1,1,0},{0,2,2,0}});ask(44,b);ask(44,b);
        auto out=ask(43,target(type,0,8));EXPECT_EQ(get(out,46,2),2u)<<"GET returns the complete current page";
        EXPECT_EQ(Bytes(out.begin()+50,out.end()),Bytes(b.begin()+8,b.end()));
        auto bad=map(type,{{0,3,3,0},{0,8,4,0}});ask(44,bad,7);
        out=ask(43,target(type,0,8));EXPECT_EQ(get(out,46,2),2u)<<"invalid final mapping leaves the entire old set";
        auto conflict=type==14?map(type,{{0,4,4,0},{0,5,4,0}}):map(type,{{0,4,4,0},{0,4,5,0}});
        ask(44,conflict,7);
        auto oldconflict=type==14?map(type,{{0,7,1,0}}):map(type,{{0,1,7,0}});ask(44,oldconflict,7);
        auto remove=map(type,{{0,1,1,0},{0,1,1,0}});ask(45,remove);ask(45,remove,7);
        out=ask(43,target(type,0,8));EXPECT_EQ(get(out,46,2),1u)<<"duplicate removes affect the live set once";
        auto page=target(type,0,8);put(page,4,65535,2);ask(43,page,7);
        ask(45,map(type,{{0,2,2,0}}));
    }
    ask(44,map(14,{{0,7,7,0}}));
    auto format=target(5,0,12);put(format,4,0x0205022000806000ull,8);
    ask(8,format,7);EXPECT_EQ(input[0].channel,7u)<<"format refusal leaves every mapped channel";
    streaming=true;ask(44,map(15,{{0,1,1,0}}),7);streaming=false;
    for(auto r:std::vector<aecp_mapping>{{65535,0,0,0},{0,0,65535,0},{0,0,0,1}})ask(44,map(14,{r}),7);
    maps[0].capacity=maps[0].count;ask(44,map(14,{{0,2,2,0}}),8);
    ask(43,Bytes(7),7);ask(43,target(0,0,8),11);ask(43,target(14,65535,8),2);
    auto b=target(14,0,8);put(b,4,177,2);ask(44,b,7);put(b,4,1,2);ask(44,b,7);
    desc(14).value[17]=1;ask(43,target(14,0,8),11);desc(14).length=19;ask(43,target(14,0,8),10);
}

TEST_F(Core, CounterNoticesCoalesceAndWaitForEligibility)
{
    register_controller();sent.clear();aecp_changed(&a,5,0,8);drain();ASSERT_EQ(sent.size(),1u);
    EXPECT_EQ(get(sent[0].second,36,2),0x8029u);EXPECT_EQ(get(sent[0].second,42,4),0xf3fu);
    for(unsigned n=0;n<10;++n)aecp_changed(&a,5,0,8);
    sent.clear();ms=1006;drain();EXPECT_TRUE(sent.empty());ms=1007;drain();ASSERT_EQ(sent.size(),1u);
    EXPECT_EQ(get(sent[0].second,34,2),1u)<<"sequence advances for emitted notices only";
    aecp_changed(&a,5,0,1);aecp_changed(&a,9,0,6);aecp_changed(&a,0xffff,0,15);
    sent.clear();drain();ASSERT_EQ(sent.size(),3u);
    for(auto&v:sent)EXPECT_TRUE(get(v.second,36,2)&0x8000u);
    aecp_changed(&a,5,0,1);observations=false;drain(); // failed snapshots never claim SUCCESS
}

// #1234: the clock is in whole milliseconds, and a frame leaves anywhere within one. #1252: the first can take 5.1 ms
// longer than the second behind the mailbox (egress_bound.py), and they are a second apart on the line.
TEST_F(Core, CounterNoticesLeaveAFullSecondApart)
{
    register_controller();
    for(uint32_t first:{5000000u,8000001u,11000500u,14000999u}){
        sent.clear();ms=first/1000u;aecp_changed(&a,5,0,8);drain();ASSERT_EQ(sent.size(),1u);
        aecp_changed(&a,5,0,8);sent.clear();
        while(sent.empty()&&ms<first/1000u+1100u){++ms;drain();}
        ASSERT_EQ(sent.size(),1u);
        // the soonest: as its millisecond begins
        EXPECT_GE(ms*1000u-first,1006000u)<<"microseconds after one that left at "<<first;
        EXPECT_LE(ms*1000u-first,1007000u)<<"and no later than it must";
    }
}

TEST_F(Core, FailedSnapshotRetriesAndUnsupportedEventsAreDiscarded)
{
    register_controller();sent.clear();observations=false;
    aecp_changed(&a,5,0,15);aecp_changed(&a,0,0,15);aecp_changed(&a,36,0,7);
    drain();EXPECT_TRUE(sent.empty());
    EXPECT_EQ(events[&desc(5)-descriptors.data()].pending,9u);
    EXPECT_EQ(events[&desc(0)-descriptors.data()].pending,0u);
    EXPECT_EQ(events[&desc(36)-descriptors.data()].pending,0u);
    observations=true;++ms;drain();ASSERT_EQ(sent.size(),2u);
    EXPECT_EQ(get(sent[0].second,36,2),0x800fu);
    EXPECT_EQ(get(sent[1].second,36,2),0x8029u);
    EXPECT_EQ(events[&desc(5)-descriptors.data()].pending,0u);
}

TEST_F(Core, UnavailableSnapshotsDoNotBlockIndependentNoticesOrSpin)
{
    for(unsigned i=0;i<AECP_TEST_INTERFACES;++i)register_controller(CTLR+i,i);
    sent.clear();unsigned reads=0;bool recovered=false,counters_ready=false;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){
        ++reads;*v={};return recovered;});
    ON_CALL(mock,Counters).WillByDefault([&](unsigned,uint16_t t,uint16_t,aecp_counters*v){
        ++reads;v->valid=1;v->value[0]=42;return counters_ready||t!=5;});
    aecp_changed(&a,5,0,9);aecp_changed(&a,6,0,1);
    aecp_changed(&a,9,0,14);aecp_changed(&a,36,0,8);
    room=false;EXPECT_TRUE(aecp_poll(&a));
    auto attempts=reads;
    for(unsigned n=0;n<20;++n)EXPECT_TRUE(aecp_poll(&a));
    EXPECT_EQ(reads,attempts)<<"backpressure retains the built independent snapshot";
    room=true;drain();
    EXPECT_EQ(sent.size(),4u*AECP_TEST_INTERFACES)<<"available descriptors progress past failed snapshots";
    for(unsigned i=0;i<AECP_TEST_INTERFACES;++i){
        unsigned count=0;for(auto&p:sent)count+=p.first==i;
        EXPECT_EQ(count,4u)<<"independent notices reach every interface";
    }
    attempts=reads;
    for(unsigned n=0;n<20;++n)EXPECT_FALSE(aecp_poll(&a))<<"failed snapshots permit loop sleep";
    EXPECT_EQ(reads,attempts)<<"failed snapshots wait for a timed retry";
    EXPECT_CALL(mock,Timer(true,1)).Times(testing::AtLeast(1));
    EXPECT_FALSE(aecp_poll(&a));testing::Mock::VerifyAndClearExpectations(&mock);
    counters_ready=true;ms=1;sent.clear();drain();
    EXPECT_EQ(sent.size(),AECP_TEST_INTERFACES)<<"same descriptor counters recover while its stream stays unavailable";
    // The stream notices failed again at 1 ms, so their next retry backs off to 3 ms.
    recovered=true;ms=2;drain();EXPECT_EQ(sent.size(),AECP_TEST_INTERFACES)<<"the second retry waits 2 ms";
    ms=3;drain();
    EXPECT_EQ(sent.size(),3u*AECP_TEST_INTERFACES)<<"every retained failed event recovers";
    for(auto &e:events)EXPECT_EQ(e.retry_pending,0u);
    aecp_changed(&a,5,0,8);sent.clear();ms=1007;drain();EXPECT_TRUE(sent.empty());
    ms=1008;drain();EXPECT_EQ(sent.size(),AECP_TEST_INTERFACES)<<"recovered counters retain completion spacing";
    ms=UINT32_MAX;recovered=false;aecp_changed(&a,5,0,1);sent.clear();drain();
    recovered=true;ms=0;drain();EXPECT_EQ(sent.size(),AECP_TEST_INTERFACES)<<"retry deadline survives clock wrap";
}

// #665: a notice whose observation stays unavailable is retried after 1, 2,
// 4, then every 8 ms (AECP_RETRY_MAX_MS), leaves at the first retry after
// the port answers, and a delivered notice starts the next failure at 1 ms.
TEST_F(Core, UnavailableNoticeRetriesBackOffToEightMilliseconds)
{
    register_controller();sent.clear();unsigned reads=0;bool ready=false;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){
        ++reads;*v={};return ready;});
    aecp_changed(&a,5,0,1);
    std::vector<uint32_t> attempts;
    for(ms=0;ms<40;++ms){unsigned before=reads;drain();if(reads!=before)attempts.push_back(ms);}
    EXPECT_EQ(attempts,(std::vector<uint32_t>{0,1,3,7,15,23,31,39}))<<"retries back off 1, 2, 4, then every 8 ms";
    EXPECT_TRUE(sent.empty());
    ready=true;ms=46;drain();EXPECT_TRUE(sent.empty())<<"no attempt before the retry is due";
    ms=47;drain();EXPECT_EQ(sent.size(),1u)<<"the notice leaves at the retry after the port answers";
    ready=false;aecp_changed(&a,5,0,1);ms=100;drain();unsigned before=reads;ms=101;drain();
    EXPECT_GT(reads,before)<<"a delivered notice starts the next backoff at 1 ms";
}

// THE RETRY (#665, ctrl_loop.h): with retry_hold, aecp_poll builds no notice, holds a due retry, arms no timer for it
// and reports it owed, and aecp_retry tries it, once nothing aecp_poll sends or answers first is owed, leaving the
// hold set, and sends what it built before it returns.
TEST_F(Core, HeldRetryWaitsForTheRoundAndTheRoundForAnOwedResponse)
{
    register_controller();sent.clear();
    unsigned reads=0;uint32_t timer_at=0;bool answers=false;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){++reads;*v={};return answers;});
    ON_CALL(mock,Timer).WillByDefault([&](bool armed,uint32_t at){timer_at=armed?at:0u;});
    a.retry_hold=true;
    aecp_changed(&a,5,0,1);EXPECT_TRUE(aecp_poll(&a))<<"a notice not yet tried is reported owed";
    EXPECT_EQ(reads,0u)<<"aecp_poll builds no notice: it waits for the round";
    EXPECT_FALSE(aecp_retry(&a,1u,0u));const unsigned first=reads;ASSERT_GT(first,0u);ASSERT_EQ(timer_at,1u);
    ms=1;EXPECT_TRUE(aecp_poll(&a))<<"a held retry is reported owed";
    EXPECT_EQ(reads,first)<<"aecp_poll holds a due retry";
    EXPECT_GT(timer_at,1u)<<"a held retry arms no timer: only the registration's deadline stands";
    a.response_owed=true;
    EXPECT_TRUE(aecp_retry(&a,1u,0u));EXPECT_EQ(reads,first)<<"the round waits while a response is owed";
    a.response_owed=false;a.notify=true;
    EXPECT_TRUE(aecp_retry(&a,1u,0u));EXPECT_EQ(reads,first)<<"the round waits while a notice is owed";
    a.notify=false;a.waiting=true;
    EXPECT_TRUE(aecp_retry(&a,1u,0u));EXPECT_EQ(reads,first)<<"the round waits while a command waits on its apply";
    a.waiting=false;a.start_pending=true;
    EXPECT_TRUE(aecp_retry(&a,1u,0u));EXPECT_EQ(reads,first)<<"the round waits while a START or STOP is pending";
    a.start_pending=false;a.owed_count=1u;
    EXPECT_TRUE(aecp_retry(&a,1u,0u));EXPECT_EQ(reads,first)<<"the round waits while the owed-notice queue holds a notice";
    a.owed_count=0u;
    EXPECT_FALSE(aecp_retry(&a,1u,0u));EXPECT_GT(reads,first)<<"and tries the retry once none is";
    EXPECT_EQ(timer_at,3u)<<"the round arms the timer for the next retry";
    EXPECT_TRUE(a.retry_hold)<<"the round leaves the hold as it found it";
    // the next retry, 2 ms on, finds the port answering: the round builds the notice and sends it
    answers=true;ms=3;
    EXPECT_FALSE(aecp_retry(&a,1u,0u))<<"a round that builds a notice owes nothing once it is sent";
    EXPECT_FALSE(a.notify)<<"(the notice sent in the round)";
    EXPECT_EQ(sent.size(),1u)<<"to its recipient";
    // the next finds no room for its frame: it stays owed, for the pass that sends it
    ON_CALL(mock,Send).WillByDefault([](unsigned,const uint8_t*,size_t,uint32_t){return false;});
    ms=4;aecp_changed(&a,5,0,1);
    EXPECT_TRUE(aecp_retry(&a,2u,0u))<<"a round whose notice the ring refused stays owed";
    EXPECT_TRUE(a.notify)<<"(the notice it built, still to send)";
    a.notify=false;
    ms=5;aecp_changed(&a,5,0,1);aecp_changed(&a,6,0,1);
    const unsigned tried=reads;
    (void)aecp_retry(&a,2u,0u);
    EXPECT_EQ(reads,tried+1u)<<"and a round builds nothing over the notice it owes";
    a.notify=false;
    // an instance not yet opened, as the loop may call the round before AECP opens, tries nothing
    aecp other{};auto other_events=events;auto other_cfg=cfg;other_cfg.events=other_events.data();
    ASSERT_TRUE(aecp_init(&other,&other_cfg,&ports));other.retry_hold=true;
    aecp_changed(&other,5,0,1);const unsigned before=reads;
    EXPECT_FALSE(aecp_retry(&other,1u,0u));EXPECT_EQ(reads,before)<<"a round before the open tries nothing";
}

// THE RETRY's pace (#665, ctrl_loop.h): aecp_retry_aged is true for a notice that waits, a held retry or one no retry
// holds, only while nothing waits ahead of the round and past the pace the round before it set, and a round leaves none
// held until the next comes due.
TEST_F(Core, HeldRetryIsAgedAtTheRoundsPaceWhenTheRoundCouldTakeIt)
{
    register_controller();sent.clear();
    unsigned reads=0;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){++reads;*v={};return false;});
    a.retry_hold=true;
    EXPECT_FALSE(aecp_retry_aged(&a,0u))<<"nothing held, nothing aged";
    ms=10;aecp_changed(&a,5,0,1);(void)aecp_poll(&a);
    EXPECT_TRUE(a.retry_held)<<"a notice no retry holds waits as a held one does";
    EXPECT_TRUE(aecp_retry_aged(&a,3u))<<"and the first round has no pace before it";
    EXPECT_FALSE(aecp_retry_aged(&a,3u))<<"an aged round sets the pace, which holds the next off";
    ms=12;EXPECT_FALSE(aecp_retry_aged(&a,3u))<<"for all of pace_ms";
    ms=13;a.response_owed=true;EXPECT_FALSE(aecp_retry_aged(&a,0u))<<"no retry is aged while a response is owed";
    a.response_owed=false;a.notify=true;EXPECT_FALSE(aecp_retry_aged(&a,0u))<<"nor while a notice is owed";
    a.notify=false;a.waiting=true;EXPECT_FALSE(aecp_retry_aged(&a,0u))<<"nor while a command waits on its apply";
    a.waiting=false;a.start_pending=true;
    EXPECT_FALSE(aecp_retry_aged(&a,0u))<<"nor while a START or STOP is pending";
    a.start_pending=false;
    EXPECT_TRUE(aecp_retry_aged(&a,0u))<<"until the pace has passed and nothing waits";
    const unsigned tried=reads;EXPECT_FALSE(aecp_retry(&a,1u,0u));ASSERT_GT(reads,tried);
    EXPECT_FALSE(a.retry_held)<<"a round leaves no retry held until the next comes due";
    EXPECT_FALSE(aecp_retry_aged(&a,0u))<<"so none is aged";
    ms=14;(void)aecp_poll(&a);ASSERT_TRUE(a.retry_held)<<"(the retry 1 ms on is held again)";
    EXPECT_TRUE(aecp_retry_aged(&a,0u))<<"and aged at the pace";
}

// #1186: the core keeps the end of a counters notice's wait (Milan v1.2 5.4.5.2, Table 5.22) and of a round's pace
// for good, in 32 bits of milliseconds. Neither may hold anything back once it is over, however long ago that was, but
// for the two seconds before it comes round again, once in 49.7 days: 4 s for the two together. Each must hold until it
// is over, the clock's wrap between the two included.
namespace {
constexpr uint32_t DAY=86400000u;
constexpr uint32_t ROUND_PACE=4u;
constexpr uint32_t SECOND=1007u; // a counters notice's wait: a full second on the line
// the clock at the last one: any, at 0, wrapping within the wait after it, and at 0 as that wait ends
constexpr uint32_t LAST[]={5000u,0u,UINT32_MAX-400u,0u-SECOND};
struct OldWaits : Core {
    // An entity that has served for a day, each frame of a notice in a round's pass (`hold`) or the poll's.
    void serve(uint32_t at,bool hold) {
        ms=at-DAY;ASSERT_TRUE(aecp_init(&a,&cfg,&ports));a.retry_hold=hold;aecp_open(&a);
        ASSERT_EQ(change(ms),1u)<<"the first counters notice waits on none before it";
    }
    // The passes at this moment. A frame sent in them leaves `late` ms after the time the core last read.
    unsigned passes(uint32_t late=0) {
        sent.clear();
        for(unsigned n=0;n<4;++n){
            (void)aecp_poll(&a);
            if(a.retry_hold&&aecp_retry_aged(&a,ROUND_PACE))(void)aecp_retry(&a,1u,1000000);
            for(auto c:completions)aecp_tx_complete(&a,c,ms+late);
            completions.clear();
        }
        return std::count_if(sent.begin(),sent.end(),[](auto &s){return get(s.second,36,2)==(0x8000u|41u);});
    }
    // STREAM_INPUT 0's counters change at `at`, a controller registered: how many counters notices go then.
    unsigned change(uint32_t at,uint32_t late=0) {
        ms=at;register_controller();aecp_changed(&a,5,0,8);return passes(late);
    }
    // How many milliseconds a change at `from` waits for its counters notice.
    unsigned held(uint32_t from) {
        unsigned n=0;
        for(unsigned went=change(from);went==0u&&n<5000u;went=passes()){++n;++ms;}
        return n;
    }
};
}

TEST_F(OldWaits, CountersNoticeGoesHoweverOldTheLastOneIs)
{
    for(bool hold:{false,true})for(uint32_t last:LAST)for(unsigned days:{1,20,26,45,49,51}){
        serve(last,hold);ASSERT_EQ(change(last),1u);
        EXPECT_EQ(change(last+days*DAY),1u)<<"a counters notice goes "<<days<<" days after the last, sent at "<<last
                                          <<(hold?", in a round":", in the poll");
    }
}

TEST_F(OldWaits, CountersNoticesKeepASecondAcrossTheClocksWrap)
{
    for(bool hold:{false,true})for(uint32_t last:LAST)for(uint32_t late:{0u,7u}){
        serve(last,hold);ASSERT_EQ(change(last,late),1u);
        const uint32_t end=last+late+SECOND;
        EXPECT_CALL(mock,Timer(_,_)).Times(testing::AnyNumber());
        EXPECT_CALL(mock,Timer(true,end)).Times(testing::AtLeast(1));
        EXPECT_EQ(change(last+ROUND_PACE+1u),0u)<<"a counters notice waits out the second after one that left "<<late
                                                <<" ms late, at "<<last;
        testing::Mock::VerifyAndClearExpectations(&mock);
        ms=end-1u;EXPECT_EQ(passes(),0u)<<"to its last millisecond";
        ms=end;EXPECT_EQ(passes(),1u)<<"and goes as the second ends";
    }
}

TEST_F(OldWaits, RoundIsAgedHoweverOldTheLastOneIs)
{
    for(uint32_t last:LAST)for(unsigned days:{0,20,26,45,51}){
        serve(last,true);ms=last;register_controller();aecp_changed(&a,5,0,8);(void)aecp_poll(&a);
        ASSERT_TRUE(aecp_retry_aged(&a,ROUND_PACE));
        ms=last+ROUND_PACE-1u;EXPECT_FALSE(aecp_retry_aged(&a,ROUND_PACE))<<"a round keeps the pace after one at "<<last;
        ms=last+ROUND_PACE+days*DAY;
        EXPECT_TRUE(aecp_retry_aged(&a,ROUND_PACE))<<"a round is aged "<<days<<" days after the last, at "<<last;
    }
}

// Once in 49.7 days a kept deadline lies ahead again, at most two seconds of it taken for a wait.
TEST_F(OldWaits, AnOldWaitHoldsForTwoSecondsBeforeItComesRoundAgain)
{
    for(uint32_t last:LAST){
        const uint32_t second=last+SECOND;
        const uint32_t pace=last+ROUND_PACE;
        serve(last,false);ASSERT_EQ(change(last),1u);
        EXPECT_EQ(change(second-2001u),1u)<<"a counters notice whose old second is 2001 ms ahead is old, at "<<last;
        serve(last,false);ASSERT_EQ(change(last),1u);
        EXPECT_EQ(change(second-2000u),0u)<<"2000 ms ahead it waits";
        ms=second-1u;EXPECT_EQ(passes(),0u);ms=second;EXPECT_EQ(passes(),1u)<<"until it comes round";
        for(uint32_t ahead:{2001u,2000u}){
            serve(last,true);ms=last;register_controller();aecp_changed(&a,5,0,8);(void)aecp_poll(&a);
            ASSERT_TRUE(aecp_retry_aged(&a,ROUND_PACE));
            ms=pace-ahead;EXPECT_EQ(aecp_retry_aged(&a,ROUND_PACE),ahead==2001u)<<"a pace "<<ahead<<" ms ahead";
        }
    }
}

// The two one after the other: the notice's old second, then the old pace of the round it needs.
TEST_F(OldWaits, TwoOldWaitsHoldANoticeForFourSecondsAtMost)
{
    const uint32_t last=120000u;
    const uint32_t round=last+SECOND+2000u;
    auto rounds=[&]{
        serve(last,true);EXPECT_EQ(change(last),1u);
        ms=round-ROUND_PACE;aecp_changed(&a,5,0,1);(void)passes();
        EXPECT_EQ(a.retry_pace,round)<<"a round of another notice, its pace over as the second old wait begins";
    };
    rounds();EXPECT_EQ(held(round-4000u),4000u)<<"2000 ms for each old wait";
    rounds();EXPECT_EQ(held(round-4001u),0u)<<"and no change is held for longer";
}

// Before a descriptor's first counters notice counter_at is 0, so the clock's wrap is the end of its old second.
TEST_F(OldWaits, TheFirstNoticeWaitsAsLongAtTheClocksWrap)
{
    auto rounds=[&]{
        ms=1000u;ASSERT_TRUE(aecp_init(&a,&cfg,&ports));a.retry_hold=true;aecp_open(&a);
        ms=2000u-ROUND_PACE;register_controller();aecp_changed(&a,5,0,1);(void)passes();
        ASSERT_EQ(a.retry_pace,2000u)<<"a round of another notice, its pace over 2000 ms after the wrap";
    };
    rounds();EXPECT_EQ(held(0u-2000u),4000u)<<"the first notice waits for 0, then for the old pace";
    rounds();EXPECT_EQ(held(0u-2001u),0u)<<"and the first one for no longer";
}

// #665: the event and registry scans walk aecp.live and aecp.used only, so
// each must hold exactly what the full scans visited: the events holding a
// notice or a retry, in descriptor order, and the used registrations.
namespace {
struct Indexed : Core {
    void expect_indexed() {
        std::vector<size_t> live,held;
        for(unsigned k=a.live;k!=0u&&live.size()<=model.count;k=events[k-1].next)live.push_back(k-1);
        for(size_t n=0;n<model.count;++n)if(events[n].pending|events[n].retry_pending)held.push_back(n);
        EXPECT_EQ(live,held)<<"aecp.live holds the events with a notice or a retry, in descriptor order";
        for(unsigned i=0;i<AECP_INTERFACES;++i)for(unsigned n=0;n<AECP_REGISTRATIONS;++n)
            EXPECT_EQ((a.used[i]>>n)&1u,a.registry[i][n].used?1u:0u)<<"aecp.used mirrors registration "<<i<<","<<n;
    }
    size_t index(unsigned type,unsigned at=0) { return size_t(&desc(type,at)-descriptors.data()); }
};
}

TEST_F(Indexed, LiveEventsAreTheHeldNoticesInDescriptorOrder)
{
    register_controller();sent.clear();expect_indexed();
    ASSERT_LT(index(5),index(6));ASSERT_LT(index(6),index(9));ASSERT_LT(index(9),index(36));
    aecp_changed(&a,36,0,8);expect_indexed();     // the first, into an empty list
    aecp_changed(&a,5,0,1);expect_indexed();      // ahead of every held event
    aecp_changed(&a,9,0,2);expect_indexed();      // between two held events
    aecp_changed(&a,6,0,1);expect_indexed();
    aecp_changed(&a,5,0,8);expect_indexed();      // an event already held is not linked twice
    aecp_changed(&a,0,0,15);expect_indexed();     // the ENTITY supports none: nothing is held
    EXPECT_EQ(events[index(0)].pending,0u);
    std::vector<std::pair<unsigned,unsigned>> order;
    for(unsigned n=0;n<8&&a.live!=0u;++n){
        sent.clear();drain();expect_indexed();
        for(auto&[i,p]:sent){(void)i;order.emplace_back(get(p,36,2)&0x7fffu,get(p,38,2));}
    }
    EXPECT_EQ(order,(std::vector<std::pair<unsigned,unsigned>>{{15,5},{41,5},{15,6},{39,9},{41,36}}))
        <<"notices leave in descriptor order whatever order their changes came in";
    EXPECT_EQ(a.live,0u)<<"a built notice that leaves its event holding nothing unlinks it";
}

TEST_F(Indexed, FailedNoticesStayLinkedAndOpenRelinksDirectWrites)
{
    register_controller();sent.clear();observations=false;
    aecp_changed(&a,6,0,1);aecp_changed(&a,5,0,9);expect_indexed();
    for(ms=0;ms<20;++ms){drain();expect_indexed();}
    EXPECT_TRUE(sent.empty());EXPECT_NE(events[index(5)].retry_pending,0u);
    observations=true;ms=40;drain();expect_indexed();EXPECT_EQ(a.live,0u);
    events[index(9)].pending=2;events[index(36)].retry_pending=8;events[index(36)].pending=8;
    aecp_open(&a);expect_indexed();
    EXPECT_EQ(a.live,uint16_t(index(9)+1))<<"the open's rescan links what was set before it";
}

TEST_F(Indexed, RefusesAModelTheEventLinksCannotIndex)
{
    // A model every other check accepts, so only the links' bound refuses it.
    std::vector<aecp_descriptor> many(0xffffu);std::vector<aecp_event> rows(0xffffu);
    std::copy(descriptors.begin(),descriptors.begin()+model.count,many.begin());
    for(size_t n=model.count;n<many.size();++n)many[n]={0,1,0,4,values.data(),values.data()};
    aecp b{};aecp_model large{many.data(),many.size(),model.configurations};
    aecp_config c=cfg;c.model=&large;c.events=rows.data();
    EXPECT_FALSE(aecp_init(&b,&c,&ports))<<"aecp.live links descriptor indices + 1 in 16 bits";
    large.count=0xfffeu;
    EXPECT_TRUE(aecp_init(&b,&c,&ports))<<"the largest model the links index is accepted";
}

TEST_F(Indexed, RegistryScansSkipUnusedRegistrations)
{
    register_controller(CTLR);register_controller(CTLR+1);expect_indexed();
    EXPECT_EQ(a.used[0],3u);
    ask(37,{},0,CTLR);expect_indexed();EXPECT_EQ(a.used[0],2u)<<"deregistration clears its bit only";
    sent.clear();ms=42345;drain();expect_indexed();
    ASSERT_EQ(sent.size(),1u)<<"the remaining registration alone is probed";
    auto reply=sent[0].second;put(reply,0,MAC,6);put(reply,6,CMAC,6);reply[15]=1;
    aecp_rx(&a,0,reply.data(),reply.size());
    EXPECT_EQ(a.registry[0][1].probing,0u)<<"a reply past an unused registration reaches its own";
    sent.clear();ms=2*42345;drain();ms+=250;drain();ms+=250;drain();expect_indexed();
    EXPECT_EQ(a.used[0],0u)<<"an unanswered probe frees its registration and its bit";
    ask(4,Bytes(8),0,CTLR+1);expect_indexed();
}

// #665: aecp_find answers from aecp.runs. A model aecp_image_load built is one
// run per key; any other placement is found as a scan of the model finds it.
TEST_F(Indexed, FindAnswersEachKeyAsAScanOfTheModel)
{
    for(unsigned t=0;t<AECP_DESCRIPTOR_TYPES;++t) {
        EXPECT_NE(a.runs[0][t].count,AECP_RUN_SCAN)<<"aecp_image_load's model is one run per key: "
                                                      "aecp_find never scans it, type "<<t;
    }
    EXPECT_EQ(aecp_find(&a,0,0,0),&descriptors[0]);
    // A model rebuilt for this case: runs that start past index 0, skip an
    // index, recur after another key, or sit outside the indexed keys.
    std::vector<aecp_descriptor> rows{
        {0,0,0,4,nullptr,nullptr},{0,5,0,4,nullptr,nullptr},{0,5,1,4,nullptr,nullptr},
        {0,6,1,4,nullptr,nullptr},{0,6,0,4,nullptr,nullptr},{0,6,2,4,nullptr,nullptr},
        {0,9,0,4,nullptr,nullptr},{0,5,2,4,nullptr,nullptr},{1,5,0,4,nullptr,nullptr},
        {0,AECP_DESCRIPTOR_TYPES,0,4,nullptr,nullptr},{0,9,2,4,nullptr,nullptr},{0,14,0,4,nullptr,nullptr},
        {0,14,2,4,nullptr,nullptr}};
    aecp_model irregular{rows.data(),rows.size(),2};
    aecp b{};
    b.cfg.model=&irregular;
    aecp_index(&b);
    EXPECT_EQ(b.runs[0][0].count,1u);
    EXPECT_EQ(b.runs[0][1].count,0u)<<"a key the model lacks has an empty run";
    for(unsigned t:{5u,6u,9u,14u}) {
        EXPECT_EQ(b.runs[0][t].count,AECP_RUN_SCAN)<<"a key that is not one run from index 0 is scanned, type "<<t;
    }
    for(unsigned c=0;c<=2;++c) {
        for(unsigned t=0;t<=AECP_DESCRIPTOR_TYPES+1;++t) {
            for(unsigned i=0;i<=rows.size();++i) {
                aecp_descriptor *want=nullptr;
                for(auto &d:rows) {
                    if(want==nullptr&&d.configuration==c&&d.type==t&&d.index==i) { want=&d; }
                }
                EXPECT_EQ(aecp_find(&b,uint16_t(c),uint16_t(t),uint16_t(i)),want)
                    <<"aecp_find finds what a scan of the model finds: configuration "<<c<<", type "<<t<<", index "<<i;
            }
        }
    }
}

TEST_F(Indexed, AKeyChangedAfterInitIsFoundOnlyAfterARebuild)
{
    auto &clock=desc(10);
    clock.type=21; // in place, to a type the model lacks
    EXPECT_NE(stale_key(),"")<<"a key changed after aecp_init is found where it was until aecp_index runs";
    aecp_index(&a);
    EXPECT_EQ(stale_key(),"");
    EXPECT_EQ(aecp_find(&a,0,21,0),&clock)<<"aecp_index finds a changed key where it now is";
    rekey([&]{clock.type=10;});
    EXPECT_EQ(aecp_find(&a,0,21,0),nullptr)<<"a rebuilt index keeps no run of a key the model no longer holds";
    EXPECT_EQ(aecp_find(&a,0,10,0),&clock);
}

TEST_F(Core, StaticMapsPreventOrphaningFormats)
{
    auto &port=desc(14), &map=desc(10); // Replace an unrelated row with a synthetic AUDIO_MAP.
    rekey([&]{map.type=23;map.index=0;});map.length=24;std::fill(map.value,map.value+24,0);
    put(map.value+4,8,2);put(map.value+6,2,2);
    put(map.value+8,1,2);put(map.value+10,7,2); // another stream does not constrain stream zero
    put(map.value+16,0,2);put(map.value+18,7,2);
    put(port.value+16,1,2);put(port.value+18,0,2);
    auto body=target(5,0,12);uint64_t old=get(desc(5).value+74,8);
    put(body,4,(old&~(uint64_t(1023)<<22))|(uint64_t(4)<<22),8);
    ask(8,body,7);EXPECT_EQ(get(desc(5).value+74,8),old);
    put(map.value+18,3,2);ask(8,body);
    for(auto damaged:std::vector<std::pair<unsigned,unsigned>>{{4,25},{6,3}}){
        auto oldfield=get(map.value+damaged.first,2);put(map.value+damaged.first,damaged.second,2);
        ask(8,body,7);put(map.value+damaged.first,oldfield,2);
    }
    map.length=7;ask(8,body,7);map.length=24;rekey([&]{map.index=1;});ask(8,body,7);rekey([&]{map.index=0;});
    port.length=19;ask(8,body,7);port.length=20;
    rekey([&]{map.index=65535;});put(port.value+18,65535,2);put(port.value+16,2,2);ask(8,body,7);
}

TEST_F(Core, OutputMappingsHaveOneGlobalOwner)
{
    aecp_mapping other_rows[]={{0,1,0,0},{1,0,1,0}};
    aecp_map other[]={maps[0],maps[1],{15,1,0,8,other_rows,2,2,nullptr,0}};
    a.cfg.maps=other;a.cfg.map_count=3;
    auto b=target(15,0,16);put(b,4,1,2);put(b,10,1,2);put(b,12,1,2);
    ask(44,b,7);EXPECT_EQ(other[1].count,0u)<<"another port already owns this stream channel";
    other[2].configuration=1;ask(44,b);EXPECT_EQ(other[1].count,1u);
    other[2].configuration=0;put(b,10,2,2);put(b,12,2,2);ask(44,b);EXPECT_EQ(other[1].count,2u);
    observations=false;put(b,10,3,2);put(b,12,3,2);ask(44,b,7);
}

// A platform that applies an output map edit while its stream runs states it (aecp_config.maps_while_running; Milan
// v1.2 5.3.9.1): GET_MILAN_INFO sets TALKER_DYNAMIC_MAPPINGS_WHILE_RUNNING (Table 5.20), and the edit of a streaming
// output is taken without a running check (5.4.2.27). Without it, the edit is refused and features_flags is 0.
TEST_F(Core, MapsWhileRunningAreStatedAndTaken)
{
    auto info=[this]{
        Bytes body={0xc5,0x0a,0xc1,0,0,0,0,0};auto p=command(0x001b,body,CTLR,0,6);
        sent.clear();aecp_rx(&a,0,p.data(),p.size());drain();
        return sent.size()==1u?get(sent.front().second,50,4):~0ull;
    };
    auto b=target(15,0,16);put(b,4,1,2);put(b,10,1,2);put(b,12,1,2);
    streaming=true;
    ask(44,b,7);EXPECT_EQ(maps[1].count,0u)<<"without maps_while_running an edit of a streaming output is refused";
    EXPECT_EQ(info(),0u)<<"without maps_while_running GET_MILAN_INFO's features_flags is 0";
    a.cfg.maps_while_running=true;briefs.clear();
    ask(44,b);EXPECT_EQ(maps[1].count,1u)<<"with maps_while_running the edit of a streaming output is taken";
    EXPECT_TRUE(briefs.empty())<<"with maps_while_running the edit makes no running check";
    EXPECT_EQ(info(),AECP_TALKER_MAPS_WHILE_RUNNING)
        <<"with maps_while_running GET_MILAN_INFO sets TALKER_DYNAMIC_MAPPINGS_WHILE_RUNNING";
}

TEST_F(Core, SavedValuesRejectWrongFieldsAndDamagedDescriptors)
{
    a.open=false;Bytes bytes(64);
    for(auto v:std::vector<aecp_value>{{AECP_CHANGE_FORMAT,0,0,0},{AECP_CHANGE_FORMAT,9,0,0},
        {AECP_CHANGE_RATE,5,0,0},{AECP_CHANGE_CLOCK,2,0,0},{AECP_CHANGE_LATENCY,5,0,0},
        {AECP_CHANGE_NAME,0,0,2},{AECP_CHANGE_IDENTIFY,26,0,0},{AECP_CHANGE_NAME,5,65535,0}}){
        EXPECT_EQ(aecp_value_restore(&a,v,bytes.data(),bytes.size()),AECP_ENTITY_MISBEHAVING);
        EXPECT_FALSE(aecp_value_latch(&a,v,bytes.data(),bytes.size()));
    }
    desc(5).length=67;
    EXPECT_EQ(aecp_value_restore(&a,{AECP_CHANGE_NAME,5,0,0},bytes.data(),64),AECP_ENTITY_MISBEHAVING);
    desc(5).length=83;
    EXPECT_EQ(aecp_value_restore(&a,{AECP_CHANGE_FORMAT,5,0,0},bytes.data(),8),AECP_ENTITY_MISBEHAVING);
    a.open=true;
    EXPECT_EQ(aecp_value_restore(&a,{AECP_CHANGE_NAME,0,0,0},bytes.data(),64),AECP_ENTITY_MISBEHAVING);
}

// #894: GET_AUDIO_MAP's response echoes its descriptor type and index and its map_index, and an ADD or REMOVE's
// its descriptor type and index (IEEE 1722.1-2021 7.4.44.2, 7.4.45.2, 7.4.46.2), as each is taken, before the
// descriptor is looked up: here one no model holds, so each is answered NO_SUCH_DESCRIPTOR.
TEST_F(Core, MapCommandsEchoTheirDescriptorAndPage)
{
    for(unsigned cmd:{43u,44u,45u}){
        Bytes body=target(15,0x0203,8);put(body,4,cmd==43u?0x0405u:0u,2);
        const Bytes got=ask(cmd,body,2);
        ASSERT_GE(got.size(),46u);
        EXPECT_TRUE(get(got,38,2)==15u&&get(got,40,2)==0x0203u&&(cmd!=43u||get(got,42,2)==0x0405u))
            <<"command "<<cmd<<": a map command's response echoes its descriptor and page";
    }
}

TEST_F(Core, MapTopologyFailuresAndEmptyPartitions)
{
    auto b=target(14,0,16);put(b,4,1,2);auto &stream=desc(5),&cluster=desc(20),&port=desc(14);
    auto add=[&]{ask(44,b,7);EXPECT_EQ(maps[0].count,0u);};
    unsigned length=stream.length;stream.length=81;add();stream.length=length;
    length=cluster.length;cluster.length=85;add();cluster.length=length;
    rekey([&]{cluster.type=21;});add();rekey([&]{cluster.type=20;});
    auto geometry=get(port.value+12,4);put(port.value+12,2,2);put(port.value+14,65535,2);
    put(b,12,1,2);add();put(b,12,0,2);put(port.value+12,geometry,4);
    a.locked=true;a.lock_owner=CTLR+1;ask(44,b,3);a.locked=false;
    for(unsigned size:{0u,177u}){maps[0].page_channels=size;ask(43,target(14,0,8),10);}
    maps[0].page_channels=8;maps[0].configuration=1;ask(43,target(14,0,8),10);maps[0].configuration=0;
    maps[0].index=1;ask(43,target(14,0,8),10);maps[0].index=0;
    put(port.value+12,0,2);auto page=ask(43,target(14,0,8));
    EXPECT_EQ(get(page,44,2),1u);EXPECT_EQ(get(page,46,2),0u);put(port.value+12,geometry,4);
    // A valid second input partition is selected by cluster geometry, not row order.
    maps[0].page_channels=4;put(b,10,7,2);put(b,12,7,2);ask(44,b);
    page=ask(43,target(14,0,8));EXPECT_EQ(get(page,46,2),0u);
    auto query=target(14,0,8);put(query,4,1,2);page=ask(43,query);EXPECT_EQ(get(page,46,2),1u);
    auto duplicate=b;duplicate.insert(duplicate.end(),b.begin()+8,b.end());put(duplicate,4,2,2);
    ask(44,duplicate);EXPECT_EQ(maps[0].count,1u);
}

TEST_F(Core, OutputPartitionGeometryUsesAllAdvertisedWidths)
{
    auto &s=desc(6),&port=desc(15);auto original=s;
    // Metadata is externally owned; malformed lists cannot create phantom pages.
    Bytes defaults(s.defaults,s.defaults+s.length);s.defaults=defaults.data();
    auto query=target(15,0,8);maps[1].page_channels=1;
    auto page=ask(43,query);EXPECT_EQ(get(page,44,2),8u);
    s.length=85;page=ask(43,query);EXPECT_EQ(get(page,44,2),1u);s.length=original.length;
    auto list=get(defaults.data()+82,4);
    put(defaults.data()+82,65535,2);page=ask(43,query);EXPECT_EQ(get(page,44,2),1u);
    put(defaults.data()+82,list,4);put(defaults.data()+84,65535,2);
    page=ask(43,query);EXPECT_EQ(get(page,44,2),1u);put(defaults.data()+82,list,4);
    auto &cluster=desc(20);rekey([&]{cluster.type=21;});query=target(14,0,8);
    page=ask(43,query);EXPECT_EQ(get(page,44,2),1u);rekey([&]{cluster.type=20;});
    cluster.length=85;page=ask(43,query);EXPECT_EQ(get(page,44,2),1u);
    (void)port;s=original;
}

TEST_F(Core, BootMapFaultsCannotPartlyReplaceTheSet)
{
    a.open=false;auto &m=maps[0];auto &input_descriptor=desc(5);aecp_mapping row{0,0,0,0};
    auto restore=[&](unsigned expected){EXPECT_EQ(aecp_map_restore(&a,&m,&row,1),expected);};
    m.index=65535;restore(10);m.index=0;
    desc(14).length=19;restore(10);desc(14).length=20;
    rekey([&]{desc(14).configuration=1;});m.configuration=1;restore(10);m.configuration=0;
    rekey([&]{desc(14).configuration=0;});
    put(desc(14).value+16,1,2);restore(7);put(desc(14).value+16,0,2);
    m.capacity=0;restore(7);m.capacity=64;
    a.in_port=true;restore(10);EXPECT_EQ(aecp_restore_settle(&a),10u);
    aecp_map_refused(&a,&m);EXPECT_EQ(events[&desc(14)-descriptors.data()].overrides,0u);a.in_port=false;
    a.open=true;restore(10);aecp_map_refused(&a,&m);a.open=false;
    m.index=65535;aecp_map_refused(&a,&m);EXPECT_EQ(aecp_restore_settle(&a),10u);m.index=0;
    m.configuration=1;EXPECT_EQ(aecp_restore_settle(&a),0u);m.configuration=0;
    m.defaults=&row;m.default_count=1;ASSERT_TRUE(aecp_restore_defaults(&a));
    aecp_map_refused(&a,&m);desc(5).length=81;EXPECT_EQ(aecp_restore_settle(&a),10u);desc(5).length=154;
    rekey([&]{input_descriptor.index=65535;});EXPECT_EQ(aecp_restore_settle(&a),10u);
    rekey([&]{input_descriptor.index=0;});
    EXPECT_EQ(aecp_restore_settle(&a),0u);EXPECT_EQ(m.count,1u);
    events[&desc(14)-descriptors.data()].overrides=0;desc(5).length=81;
    EXPECT_EQ(aecp_restore_settle(&a),10u);desc(5).length=154;rekey([&]{input_descriptor.index=65535;});
    EXPECT_EQ(aecp_restore_settle(&a),10u);rekey([&]{input_descriptor.index=0;});
    aecp_mapping rows[]={{0,0,0,0},{0,1,0,0}};
    EXPECT_EQ(aecp_map_restore(&a,&m,rows,2),7u);EXPECT_EQ(m.count,1u);
}

TEST_F(Core, ProbeRepliesResetOnlyTheirOwnInterface)
{
    register_controller();sent.clear();ms=42345;drain();ASSERT_EQ(sent.size(),1u);
    auto p=sent[0].second;uint64_t targetid=get(p,18,8),controller=get(p,26,8);
    put(p,0,MAC,6);put(p,6,CMAC,6);p[15]=1;put(p,18,targetid,8);put(p,26,controller,8);
    p[16]|=0x58; // any status counts as controller availability
    aecp_rx(&a,0,p.data(),p.size());EXPECT_EQ(a.registry[0][0].probing,0u);
    EXPECT_EQ(a.registry[0][0].deadline,84690u);
    aecp_rx(&a,0,p.data(),p.size());EXPECT_EQ(a.ignored,1u);
    put(p,26,1,8);aecp_rx(&a,0,p.data(),p.size());EXPECT_EQ(a.ignored,2u);
}

TEST_F(Core, FramingRejectsInvalidIdentityAndTruncation)
{
    auto original=command(2);
    for(size_t len=0;len<38;++len)aecp_rx(&a,0,original.data(),len);
    for(auto [at,value]:std::vector<std::array<unsigned,2>>{{0,0xff},{12,0},{14,0xfa},{15,0x10},{16,0x07},{17,1}}){
        auto p=original;p[at]=value;aecp_rx(&a,0,p.data(),p.size());
    }
    auto p=original;p[18]^=1;aecp_rx(&a,0,p.data(),p.size());p=original;p[15]=10;aecp_rx(&a,0,p.data(),p.size());
    aecp_rx(&a,2,original.data(),original.size());p.resize(AECP_FRAME_BYTES+1);aecp_rx(&a,0,p.data(),p.size());
    EXPECT_TRUE(sent.empty());EXPECT_EQ(a.ignored,2u);EXPECT_EQ(a.malformed,46u);
}

TEST_F(Core, ReentrantPortsCannotMutateState)
{
    auto p=command(2);
    EXPECT_CALL(mock,Send).WillOnce([this,&p](unsigned,const uint8_t*,size_t,uint32_t){
        aecp_open(&a);aecp_rx(&a,0,p.data(),p.size());EXPECT_FALSE(aecp_poll(&a));
        aecp_start_done(&a,true,true);aecp_changed(&a,5,0,8);aecp_tx_complete(&a,0,0);return true;});
    aecp_rx(&a,0,p.data(),p.size());drain();EXPECT_EQ(a.reentries,6u);
    EXPECT_EQ(aecp_ready(&a),true);
}

TEST_F(Core, ProbeIdentityAndSequenceMustBothMatch)
{
    register_controller();sent.clear();ms=42345;drain();ASSERT_EQ(sent.size(),1u);
    auto reply=sent[0].second;put(reply,0,MAC,6);put(reply,6,CMAC,6);reply[15]=1;
    auto wrong=reply;put(wrong,18,CTLR+1,8);aecp_rx(&a,0,wrong.data(),wrong.size());
    EXPECT_EQ(a.registry[0][0].probing,1u);
    wrong=reply;put(wrong,34,get(wrong,34,2)+1,2);aecp_rx(&a,0,wrong.data(),wrong.size());
    EXPECT_EQ(a.registry[0][0].probing,1u);EXPECT_EQ(a.ignored,2u);
    aecp_rx(&a,0,reply.data(),reply.size());EXPECT_EQ(a.registry[0][0].probing,0u);
}

TEST_F(Core, CounterTimerArmsOnlyEligibleCompletedSnapshots)
{
    auto &e=events[&desc(5)-descriptors.data()];
    e.pending=8;e.counter_at=1000;
    EXPECT_CALL(mock,Timer(true,1000)).Times(1);aecp_open(&a);
    testing::Mock::VerifyAndClearExpectations(&mock);
    a.locked=true;a.lock_deadline=500;
    EXPECT_CALL(mock,Timer(true,500)).Times(1);aecp_open(&a);
    testing::Mock::VerifyAndClearExpectations(&mock);
    a.locked=false;e.awaiting_output=true;
    EXPECT_CALL(mock,Timer(false,_)).Times(1);aecp_open(&a);
    testing::Mock::VerifyAndClearExpectations(&mock);
    e.retry_pending=1;e.retry_at=750;
    EXPECT_CALL(mock,Timer(true,750)).Times(1);aecp_open(&a);
    testing::Mock::VerifyAndClearExpectations(&mock);
    a.locked=true;a.lock_deadline=500;
    EXPECT_CALL(mock,Timer(true,500)).Times(1);aecp_open(&a);
    testing::Mock::VerifyAndClearExpectations(&mock);
    e.retry_at=250;
    EXPECT_CALL(mock,Timer(true,250)).Times(1);aecp_open(&a);
}

TEST_F(Core, MetadataConfigurationKeysAndRepeatedOverrides)
{
    auto &stream=desc(5);rekey([&]{stream.configuration=1;});
    auto map=target(14,0,16);put(map,4,1,2);ask(44,map,7);rekey([&]{stream.configuration=0;});
    maps[0].configuration=1;auto body=target(5,0,12);put(body,4,get(stream.defaults+74,8),8);ask(8,body);
    maps[0].configuration=0;maps[0].count=1;input[0]={1,0,0,0};ask(8,body);
    rekey([&]{desc(14).configuration=1;});ask(8,body);rekey([&]{desc(14).configuration=0;});
    auto &other=desc(10);auto saved=other;rekey([&]{other.type=0;});other.length=4;
    ask(6,Bytes(4));ask(6,Bytes(4));rekey([&]{other=saved;});
    auto si=target(6,0,84);put(si,4,0x20000000,4);put(si,24,100,4);ask(14,si);
    put(si,24,200,4);ask(14,si);EXPECT_EQ(latency[0],200u);
    auto fmt=target(5,0,12);put(fmt,4,(get(stream.defaults+74,8)&~(uint64_t(1023)<<22))|(uint64_t(4)<<22),8);
    ask(8,fmt);EXPECT_EQ(get(stream.value+74,8),get(fmt,4,8));
    // A row for a future configuration cannot increase the active output partition.
    rekey([&]{desc(6).configuration=1;});auto page=ask(43,target(15,0,8));EXPECT_EQ(get(page,44,2),1u);
}

TEST_F(Core, MapsCompareEveryCoordinateAndBothDirectionsOnRestore)
{
    a.open=false;
    aecp_mapping rows[]={{0,0,0,0},{0,1,1,0}};
    auto &cluster=desc(20);put(cluster.value+84,2,2);
    ASSERT_EQ(aecp_map_restore(&a,&maps[0],rows,2),0u);
    auto b=target(14,0,16);put(b,4,1,2);put(b,14,1,2);aecp_open(&a);ask(44,b);
    EXPECT_EQ(maps[0].count,3u)<<"a distinct cluster channel is a distinct input key";
    put(b,8,1,2);ask(44,b,7); // CRF has no audio channels
    put(desc(5,1).value+74,get(desc(5).value+74,8),8);
    ask(44,b,7); // a second audio stream cannot claim the same input key
    aecp_stream_info absent{};EXPECT_FALSE(aecp_stream_read(&a,5,65535,&absent));
    a.open=false;maps[1].defaults=rows;maps[1].default_count=2;
    ASSERT_TRUE(aecp_restore_defaults(&a));aecp_map_refused(&a,&maps[1]);
    EXPECT_EQ(aecp_restore_settle(&a),0u);EXPECT_EQ(maps[1].count,2u);
    aecp_mapping duplicate[]={{0,0,0,0},{0,0,0,0}};
    EXPECT_EQ(aecp_map_restore(&a,&maps[1],duplicate,2),0u);EXPECT_EQ(maps[1].count,1u);
    put(desc(6,1).value+74,get(desc(6).value+74,8),8);
    aecp_mapping outputs[]={{0,0,0,0},{1,0,1,0}};
    EXPECT_EQ(aecp_map_restore(&a,&maps[1],outputs,2),0u);EXPECT_EQ(maps[1].count,2u);
}

// #904: an ADD_AUDIO_MAPPINGS or REMOVE_AUDIO_MAPPINGS is its definition, each mapping in its turn (IEEE 1722.1-2021
// 7.4.45, 7.4.46; Milan v1.2 5.4.2.27, 5.4.2.28). A mapping is refused when it is not legal for its port, or at an
// output port when the port, read for it, reports its stream running, or when another output port's map holds its
// stream channel; an ADD's when an earlier mapping or a row of its port's map holds its key with another value; a
// REMOVE's when its port's map does not hold it. An ADD past the map's room is NO_RESOURCES. Then each mapping in turn
// adds itself where its map does not hold it, or removes the first row equal to it. Seeded edits of repeated and
// conflicting mappings against maps that hold repeated rows, rows that conflict and keys spread over the command's
// table: each edit's status, its port's map row for row, its CHANGE_MAP notice and the port's reads are the
// definition's.
TEST_F(Core, MapEditsAreTheirDefinitionRowForRow)
{
    constexpr uint16_t ILLEGAL=65535;   // no such stream: refused before its port is read
    auto same=[](const aecp_mapping &x,const aecp_mapping &y){
        return x.stream==y.stream&&x.channel==y.channel&&x.cluster==y.cluster&&x.cluster_channel==y.cluster_channel;};
    struct Outcome { unsigned status=0; std::vector<aecp_mapping> rows; unsigned reads=0; };
    auto definition=[&](bool in,bool add,const std::vector<aecp_mapping> &held,size_t room,
                        const std::vector<aecp_mapping> &owned,const std::vector<aecp_mapping> &edit,bool running){
        auto key=[in](const aecp_mapping &r){
            return in?std::make_pair(r.cluster,r.cluster_channel):std::make_pair(r.stream,r.channel);};
        auto holds=[&](auto first,auto last,const aecp_mapping &r){
            return std::any_of(first,last,[&](const aecp_mapping &x){return same(x,r);});};
        Outcome o{0,held,0};
        size_t additions=0;
        for(size_t n=0;n<edit.size();++n){
            const aecp_mapping &r=edit[n];
            bool refused=r.stream==ILLEGAL;
            if(!refused&&!in){
                ++o.reads;
                refused=running||std::any_of(owned.begin(),owned.end(),
                                             [&](const aecp_mapping &x){return x.stream==r.stream&&x.channel==r.channel;});
            }
            for(size_t k=0;add&&k<n;++k)refused=refused||(key(edit[k])==key(r)&&!same(edit[k],r));
            for(auto &x:held)refused=refused||(add&&key(x)==key(r)&&!same(x,r));
            refused=refused||(!add&&!holds(held.begin(),held.end(),r));
            if(refused){o.status=7;return o;}
            additions+=add&&!holds(held.begin(),held.end(),r)&&!holds(edit.begin(),edit.begin()+n,r);
        }
        if(additions>room){o.status=8;return o;}
        for(auto &r:edit){
            auto at=std::find_if(o.rows.begin(),o.rows.end(),[&](const aecp_mapping &x){return same(x,r);});
            if(add&&at==o.rows.end())o.rows.push_back(r);
            if(!add&&at!=o.rows.end())o.rows.erase(at);
        }
        return o;
    };
    // The fixture's legal mappings: stream 0, its channel, the port's cluster and its first channel.
    for(unsigned type:{14u,15u}){
        ASSERT_GE((get(desc(type==14u?5u:6u).value+74,8)>>22)&1023,4u);
        ASSERT_GE(get(desc(type).value+12,2),4u);
        for(unsigned k=0;k<4;++k)ASSERT_GE(get(desc(20,get(desc(type).value+14,2)+k).value+84,2),1u);
    }
    uint32_t seed=0x904u;
    auto next=[&]{seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;};
    auto legal=[&]{return aecp_mapping{0,uint16_t(next()%4),uint16_t(next()%4),0};};
    auto wide=[&]{return aecp_mapping{uint16_t(next()%8),uint16_t(next()%1024),uint16_t(next()%1024),uint16_t(next()%4)};};
    std::array<aecp_mapping,8> other{};
    std::array<aecp_map,3> pools{maps[0],maps[1],aecp_map{15,1,0,8,other.data(),0,other.size(),nullptr,0}};
    a.cfg.maps=pools.data();a.cfg.map_count=pools.size();
    unsigned reads=0,noted=0;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info *v){
        ++reads;*v={};v->running=streaming;return observations;});
    ON_CALL(mock,Changed).WillByDefault([&](aecp_change kind,uint16_t,uint16_t){noted+=kind==AECP_CHANGE_MAP;});
    std::map<std::string,unsigned> seen;
    for(unsigned c=0;c<4000&&!HasFailure();++c){
        const bool in=next()%2,add=next()%2;
        aecp_map &own=pools[in?0:1];
        std::vector<aecp_mapping> held,lawful,owned,edit;
        for(unsigned n=next()%9;n--;){
            unsigned pick=next()%20;
            aecp_mapping r=pick<12||held.empty()?legal():pick<15?held[next()%held.size()]:pick<17?legal():wide();
            if(pick==15||pick==16)r.cluster_channel=1; // another cluster channel: not legal, and at an output a conflict
            held.push_back(r);
            if(pick<12||(pick<15&&r.cluster_channel==0&&r.stream==0&&r.channel<4&&r.cluster<4))lawful.push_back(r);
        }
        for(unsigned n=next()%4;n--;)owned.push_back(next()%3?legal():wide());
        for(unsigned n=next()%11;n--;){
            unsigned pick=next()%10;
            if(!edit.empty()&&pick<3)edit.push_back(edit[next()%edit.size()]);
            else if(!lawful.empty()&&pick<(add?5u:8u))edit.push_back(lawful[next()%lawful.size()]);
            else edit.push_back(legal());
        }
        if(!edit.empty()&&next()%8==0)edit[next()%edit.size()]={ILLEGAL,0,0,0};
        const size_t room=next()%3;
        streaming=!in&&next()%10==0;
        std::copy(held.begin(),held.end(),own.rows);own.count=held.size();own.capacity=held.size()+room;
        std::copy(owned.begin(),owned.end(),other.begin());pools[2].count=owned.size();
        const Outcome want=definition(in,add,held,room,owned,edit,streaming);
        Bytes body=target(in?14:15,0,8+8*edit.size());put(body,4,edit.size(),2);
        for(size_t k=0;k<edit.size();++k){
            put(body,8+8*k,edit[k].stream,2);put(body,10+8*k,edit[k].channel,2);
            put(body,12+8*k,edit[k].cluster,2);put(body,14+8*k,edit[k].cluster_channel,2);
        }
        reads=noted=0;
        SCOPED_TRACE("edit "+std::to_string(c));
        ask(add?44:45,body,want.status);
        std::vector<aecp_mapping> got(own.rows,own.rows+own.count);
        EXPECT_TRUE(got.size()==want.rows.size()&&std::equal(got.begin(),got.end(),want.rows.begin(),same))
            <<"the edit's map is its definition's, row for row";
        EXPECT_EQ(reads,want.reads)<<"the edit reads its port for each output mapping its definition reaches";
        EXPECT_EQ(noted,want.status==0&&want.rows.size()!=held.size()?1u:0u)
            <<"the edit notifies CHANGE_MAP where its definition changes the map";
        const bool repeated=std::any_of(want.rows.begin(),want.rows.end(),[&](const aecp_mapping &x){
            return std::any_of(edit.begin(),edit.end(),[&](const aecp_mapping &r){return same(x,r);});});
        seen[std::string(add?"ADD ":"REMOVE ")+std::to_string(want.status)]++;
        seen["a REMOVE that keeps a row equal to one it removed"]+=!add&&want.status==0&&repeated;
        seen["an output edit refused after its port is read"]+=!in&&want.status==7&&want.reads!=0;
    }
    streaming=false;
    for(auto name:{"ADD 0","ADD 7","ADD 8","REMOVE 0","REMOVE 7","a REMOVE that keeps a row equal to one it removed",
                   "an output edit refused after its port is read"})
        EXPECT_GE(seen[name],20u)<<"the seeded edits include "<<name;
}

#ifdef AECP_MAP_WORK
extern "C" unsigned aecp_map_work;
#endif
// The key domain of an edit's table (aecp_maps.c, place; aecp_shape.py, key_domain): the most streams or clusters a
// key names, and the most channels one has.
constexpr unsigned KEY_FIRSTS=std::max(AECP_ENTITY_KEY_STREAMS,AECP_ENTITY_KEY_CLUSTERS);
constexpr unsigned KEY_CHANNELS=std::max(AECP_ENTITY_KEY_STREAM_CHANNELS,AECP_ENTITY_KEY_CLUSTER_CHANNELS);

// #904; #894's ruling of 2026-11-14, items 1 and 2: an edit's table holds each key at its position in the port's key
// domain, so no two keys the port accepts share a slot. Every key port 0 of each type accepts as built (accepted_keys)
// is added, in ADDs of 63 mappings, the most a legal-length command holds (IEEE 1722.1-2021 9.2.2.6), each repeating
// its keys where fewer are left, and each key is held as its own, in order; then each is removed, in REMOVEs of 63,
// and the map is empty. The work arm (AECP_MAP_WORK) runs this at every checked-in configuration and at wider
// geometries the builder accepts (aecp_arms.py, KEYS), and holds each edit to 2 (n + R) slots and held mappings for n
// mappings reading R rows of its port's map: a lookup is one slot and its key's mappings, at every geometry.
TEST_F(Core, EveryAcceptedMapKeyIsItsOwn)
{
    unsigned ports=0;
    for(unsigned type:{14u,15u}){
        const auto keys=accepted_keys(type);
        if(keys.empty())continue;
        ++ports;
        SCOPED_TRACE(std::string(type==14u?"input":"output")+" port 0, "+std::to_string(keys.size())+" keys");
        aecp_map &own=maps[type==14u?0:1];
        std::vector<aecp_mapping> pool(keys.size());
        own.rows=pool.data();own.count=0;own.capacity=pool.size();
        for(unsigned cmd:{44u,45u}){
            for(size_t start=0;start<keys.size()&&!HasFailure();start+=63){
                std::vector<aecp_mapping> rows(63);
                const size_t left=std::min<size_t>(63,keys.size()-start);
                for(size_t k=0;k<rows.size();++k)rows[k]=keys[start+k%left];
#ifdef AECP_MAP_WORK
                aecp_map_work=0;
                const size_t read=(cmd==44u?1u:2u)*own.count;
#endif
                edit_map(cmd,type,rows,0);
#ifdef AECP_MAP_WORK
                std::printf("MAP KEYS %s: %zu mappings, %zu rows, %u visits (2 (n + R) %zu)\n",cmd==44u?"ADD":"REMOVE",
                            rows.size(),read,aecp_map_work,2*(rows.size()+read));
                EXPECT_LE(aecp_map_work,2*(rows.size()+read))<<"an edit of "<<rows.size()<<" mappings reading "<<read
                                                             <<" rows visits past twice their sum";
#endif
                const std::vector<aecp_mapping> want(cmd==44u?keys.begin():keys.begin()+start+left,
                                                     cmd==44u?keys.begin()+start+left:keys.end());
                EXPECT_TRUE(same_rows(own,want))<<(cmd==44u?"an ADD of every key the port accepts holds each as its own":
                                                   "a REMOVE of every key the port accepts removes each");
            }
        }
    }
    EXPECT_GT(ports,0u)<<"a configuration has a dynamic port with keys";
}

// #904; #894's ruling of 2026-11-14, item 2: every position of the domain is one key's. The fixture widens input port
// 0's clusters and every STREAM_OUTPUT to the domain's KEY_CHANNELS channels, within the build's domain, and an ADD of
// every key then accepted holds each as its own: stream or cluster s's channel c at s x KEY_CHANNELS + c, and none
// past the table.
TEST_F(Core, EveryKeyOfTheDomainIsItsOwn)
{
    auto &input=desc(14);unsigned clusters=get(input.value+12,2),base=get(input.value+14,2);
    for(unsigned k=0;k<clusters;++k)put(desc(20,base+k).value+84,KEY_CHANNELS,2);
    const uint64_t aaf=get(desc(6).value+74,8);
    ASSERT_EQ(aaf>>56,2u);
    for(auto &d:descriptors)
        if(d.type==6u)put(d.value+74,(aaf&~(uint64_t(1023)<<22))|(uint64_t(KEY_CHANNELS)<<22),8);
    for(unsigned type:{14u,15u}){
        const auto keys=accepted_keys(type);
        ASSERT_FALSE(keys.empty());
        ASSERT_LE(keys.size(),size_t(KEY_FIRSTS)*KEY_CHANNELS);
        SCOPED_TRACE(std::string(type==14u?"input":"output")+" port 0, "+std::to_string(keys.size())+" keys");
        aecp_map &own=maps[type==14u?0:1];
        std::vector<aecp_mapping> pool(keys.size());
        own.rows=pool.data();own.count=0;own.capacity=pool.size();
        for(size_t start=0;start<keys.size();start+=63){
            const std::vector<aecp_mapping> rows(keys.begin()+start,keys.begin()+std::min<size_t>(start+63,keys.size()));
            edit_map(44,type,rows,0);
        }
        EXPECT_TRUE(same_rows(own,keys))<<"an ADD of every key of the domain holds each as its own";
    }
}

// #894's ruling of 2026-11-14, item 1: a key outside the domain, which a format or a cluster wider than the build's
// would make legal, never forms an index. It is refused at its turn as a mapping its port's geometry refuses is, with
// BAD_ARGUMENTS, before its port is read, after the earlier mappings' turns, and the map is unchanged; a key at the
// domain's last channel is accepted; and a row outside the domain in a port's map bars no mapping.
TEST_F(Core, MapKeysOutsideTheDomainAreRefusedAtTheirTurn)
{
    const uint64_t aaf=get(desc(6).value+74,8);
    ASSERT_EQ(aaf>>56,2u);
    put(desc(6).value+74,(aaf&~(uint64_t(1023)<<22))|(uint64_t(KEY_CHANNELS+1)<<22),8);
    auto &input=desc(14);unsigned base=get(input.value+14,2);
    put(desc(20,base).value+84,KEY_CHANNELS+1,2);
    unsigned reads=0;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info *v){
        ++reads;*v={};return true;});
    const uint16_t last=uint16_t(KEY_CHANNELS-1),past=uint16_t(KEY_CHANNELS);
    edit_map(44,15,{{0,0,0,0},{0,past,1,0}},7);
    EXPECT_EQ(maps[1].count,0u)<<"a key outside the domain is refused at its turn, before its port is read";
    EXPECT_EQ(reads,1u)<<"a key outside the domain is refused at its turn, before its port is read";
    edit_map(44,14,{{0,0,0,past}},7);
    EXPECT_EQ(maps[0].count,0u)<<"a key outside the domain is refused at its turn, before its port is read";
    edit_map(44,15,{{0,last,0,0}},0);
    edit_map(44,14,{{0,0,0,last}},0);
    EXPECT_TRUE(same_rows(maps[1],{{0,last,0,0}})&&same_rows(maps[0],{{0,0,0,last}}))
        <<"a key at the domain's last channel is accepted";
    output[1]={0,past,0,0};maps[1].count=2;
    edit_map(44,15,{{0,0,0,0}},0);
    EXPECT_TRUE(same_rows(maps[1],{{0,last,0,0},{0,past,0,0},{0,0,0,0}}))
        <<"a row outside the domain bars no mapping";
}

#ifdef AECP_MAP_WORK
// #904; #894's egress ruling of 2026-11-13, item 3: an ADD or REMOVE_AUDIO_MAPPINGS of n mappings that reads R rows
// of its port's and the other output ports' maps does work linear in them, refused or not: the slots and held mappings
// its lookups visit (aecp_maps.c, AECP_MAP_WORK) are at most 2 (n + R), each pass over a map counting its rows. So the
// collision cases, every mapping one key's with another value, stay under the n(n+1)/2 that a walk of the key's values
// for each mapping takes, at 8, 16, 32 and 63 mappings, 63 the most a legal-length command holds (IEEE 1722.1-2021
// 9.2.2.6). Stream input 0's format is widened to 64 channels so that 63 legal values share one input key; the output
// keys are the port's own (accepted_keys), each repeated where the port has fewer than n (#894's ruling of
// 2026-11-14, item 2).
TEST_F(Core, MapEditWorkIsLinearInItsMappings)
{
    auto &stream=desc(5);uint64_t format=get(stream.value+74,8);
    ASSERT_EQ(format>>56,2u);put(stream.value+74,(format&~(uint64_t(1023)<<22))|(uint64_t(64)<<22),8);
    const auto accepted=accepted_keys(15);
    ASSERT_FALSE(accepted.empty());
    using Rows=std::vector<aecp_mapping>;
    auto edit=[&](unsigned cmd,unsigned port,const Rows &mappings,const Rows &held,unsigned status,size_t passes){
        auto &map=maps[port==14u?0:1];
        std::copy(held.begin(),held.end(),map.rows);map.count=held.size();
        Bytes body=target(port,0,8+8*mappings.size());put(body,4,mappings.size(),2);
        for(size_t k=0;k<mappings.size();++k){
            put(body,8+8*k,mappings[k].stream,2);put(body,10+8*k,mappings[k].channel,2);
            put(body,12+8*k,mappings[k].cluster,2);put(body,14+8*k,mappings[k].cluster_channel,2);
        }
        aecp_map_work=0;ask(cmd,body,status);
        const size_t n=mappings.size(),rows=passes*held.size(),work=aecp_map_work;
        return std::make_tuple(n,rows,work);
    };
    for(unsigned n:{8u,16u,32u,63u}){
        Rows values,streams,keys,shifted,last;
        for(unsigned k=0;k<n;++k){
            values.push_back({0,uint16_t(k),0,0});   // one input key, cluster 0's channel 0, from 63 stream channels
            streams.push_back({uint16_t(k),0,0,0});  // one input key from distinct streams, the second one CRF's
            keys.push_back(accepted[k%accepted.size()]);   // the output port's keys
            shifted.push_back(keys.back());shifted.back().cluster=1;  // each of those keys with another cluster
        }
        last=Rows(keys.begin(),keys.end()-1);last.push_back(keys[0]);last.back().cluster=1;
        struct Case { const char *name; unsigned cmd,port; Rows mappings,held; unsigned status; size_t passes; bool collides; };
        const Case cases[]={
            {"a REMOVE of one key's values, its port's map holding the first",45,14,values,{values[0]},7,1,true},
            {"a REMOVE of one key from distinct streams",45,14,streams,{streams[0]},7,1,true},
            {"an ADD of the port's keys, each held with another value",44,15,keys,shifted,7,1,false},
            {"an ADD whose last mapping is its first key's with another value",44,15,last,
             Rows(keys.begin(),keys.end()-1),7,1,false},
            {"an ADD of the port's keys, accepted",44,15,keys,{},0,1,false},
            {"a REMOVE of every row it holds, accepted",45,15,keys,keys,0,2,false},
        };
        for(const auto &c:cases){
            SCOPED_TRACE(std::string(c.name)+", "+std::to_string(n)+" mappings");
            auto [count,rows,work]=edit(c.cmd,c.port,c.mappings,c.held,c.status,c.passes);
            std::printf("MAP WORK %s: %zu mappings, %zu rows, %zu visits (2 (n + R) %zu, n(n+1)/2 %zu)\n",c.name,
                        count,rows,work,2*(count+rows),count*(count+1)/2);
            EXPECT_LE(work,2*(count+rows))<<"an edit of "<<count<<" mappings reading "<<rows<<" rows visits "<<work
                                          <<" slots and held mappings, past twice their sum";
            if(c.collides){
                EXPECT_LT(work,count*(count+1)/2)<<"a collision of "<<count<<" mappings visits "<<work
                                                 <<", not under n(n+1)/2";
            }
        }
    }
}

// #894: an edit clears what it reads before it writes, and only that: the slots place() forms, MAP_DOMAIN of them,
// and each mapping's link, marks and occurrences at its turn (aecp_maps.c). Here each edit starts from the table an
// earlier one left (aecp_maps.c, stale), so a read of what it did not clear finds a mapping, refuses one or walks the
// table. With every channel widened to the domain's, as EveryKeyOfTheDomainIsItsOwn widens them, an ADD beside a row
// at the domain's last position is accepted, a REMOVE of one of two equal rows removes one, and each stays within
// 2 (n + R) visits.
TEST_F(Core, MapEditWorkReadsOnlyWhatItCleared)
{
    auto &input=desc(14);unsigned clusters=get(input.value+12,2),base=get(input.value+14,2);
    for(unsigned k=0;k<clusters;++k)put(desc(20,base+k).value+84,KEY_CHANNELS,2);
    const uint64_t aaf=get(desc(6).value+74,8);
    ASSERT_EQ(aaf>>56,2u);
    for(auto &d:descriptors)
        if(d.type==6u)put(d.value+74,(aaf&~(uint64_t(1023)<<22))|(uint64_t(KEY_CHANNELS)<<22),8);
    const size_t last=size_t(KEY_FIRSTS)*KEY_CHANNELS-1;
    unsigned type=0;
    aecp_mapping far{},near{};
    for(unsigned t:{14u,15u}){
        for(const auto &k:accepted_keys(t)){
            const size_t at=t==14u?size_t(k.cluster)*KEY_CHANNELS+k.cluster_channel:size_t(k.stream)*KEY_CHANNELS+k.channel;
            if(at==last&&type==0){type=t;far=k;near=accepted_keys(t).front();}
        }
    }
    ASSERT_NE(type,0u)<<"a port's key is at the domain's last position";
    ASSERT_FALSE(near.stream==far.stream&&near.channel==far.channel&&near.cluster==far.cluster&&
                 near.cluster_channel==far.cluster_channel);
    SCOPED_TRACE(std::string(type==14u?"input":"output")+" port 0");
    aecp_map &own=maps[type==14u?0:1];
    std::vector<aecp_mapping> pool(8);
    own.rows=pool.data();own.capacity=pool.size();
    own.rows[0]=far;own.count=1;
    aecp_map_work=0;edit_map(44,type,{near},0);
    EXPECT_TRUE(same_rows(own,{far,near}))<<"an ADD beside a row at the domain's last position is accepted";
    EXPECT_LE(aecp_map_work,2u*(1u+1u))<<"an edit of 1 mapping reading 1 row visits past twice their sum";
    own.rows[0]=near;own.rows[1]=near;own.count=2;
    aecp_map_work=0;edit_map(45,type,{near},0);
    EXPECT_TRUE(same_rows(own,{near}))<<"a REMOVE of one of two equal rows removes one";
    EXPECT_LE(aecp_map_work,2u*(1u+2u*2u))<<"an edit of 1 mapping reading 4 rows visits past twice their sum";
}
#endif

// #904: a saved output map is refused whole where another output port's map in its configuration holds one of its
// stream channels, or where two of its rows hold one with different clusters, as an ADD is, and a saved row is its own
// wherever any coordinate differs (Milan v1.2 5.4.2.27; IEEE 1722.1-2021 7.4.45).
TEST_F(Core, RestoredOutputMapsHaveOneGlobalOwner)
{
    a.open=false;
    aecp_mapping other_rows[]={{1,1,0,0},{0,3,0,0},{0,1,0,0}};
    std::array<aecp_map,3> pools{maps[0],maps[1],aecp_map{15,1,0,8,other_rows,3,3,nullptr,0}};
    a.cfg.maps=pools.data();a.cfg.map_count=pools.size();
    aecp_mapping rows[]={{0,0,0,0},{0,1,1,0}};
    EXPECT_EQ(aecp_map_restore(&a,&pools[1],rows,2),unsigned(AECP_BAD_ARGUMENTS))
        <<"another output port owns stream channel 1";
    EXPECT_EQ(pools[1].count,0u)<<"a refused saved map changes nothing";
    pools[2].configuration=1;
    EXPECT_EQ(aecp_map_restore(&a,&pools[1],rows,2),unsigned(AECP_SUCCESS))<<"a map of another configuration owns none";
    EXPECT_EQ(pools[1].count,2u);
    aecp_mapping shared[]={{0,2,0,0},{0,2,1,0}};
    EXPECT_EQ(aecp_map_restore(&a,&pools[1],shared,2),unsigned(AECP_BAD_ARGUMENTS))
        <<"two saved rows of one stream channel with different clusters conflict";
    EXPECT_EQ(pools[1].count,2u)<<"and the map keeps its rows";
    put(desc(20).value+84,2,2);
    aecp_mapping channels[]={{0,0,0,0},{0,0,0,1}};
    EXPECT_EQ(aecp_map_restore(&a,&pools[0],channels,2),unsigned(AECP_SUCCESS));
    EXPECT_EQ(pools[0].count,2u)<<"a saved row that differs only in its cluster channel is its own";
}

// #923: an accepted ADD or REMOVE_AUDIO_MAPPINGS reaches the integrator's map store before the core's map moves: one
// edit of the mappings that change the map, each once, in command order (Milan v1.2 5.4.2.27, 5.4.2.28). An edit that
// changes nothing reaches no store.
TEST_F(Core, AnAcceptedEditReachesTheStoreBeforeTheMap)
{
    store();
    auto &m=maps[0];
    std::vector<std::tuple<bool,std::vector<aecp_mapping>,size_t>> calls;   // remove, its mappings, the map's count then
    ON_CALL(mock,Edit).WillByDefault([&](bool remove,uint16_t type,uint16_t index,std::vector<aecp_mapping> rows){
        EXPECT_EQ(type,14u)<<"the edit names its port";EXPECT_EQ(index,0u);
        calls.emplace_back(remove,rows,m.count);return 0u;});
    edit_map(44,14,{{0,1,1,0}},0);
    calls.clear();edit_map(44,14,{{0,2,2,0},{0,1,1,0},{0,2,2,0},{0,3,3,0}},0);
    ASSERT_EQ(calls.size(),1u)<<"one store edit for the command";
    EXPECT_FALSE(std::get<0>(calls[0]))<<"an ADD is no removal";
    EXPECT_EQ(std::get<1>(calls[0]),(std::vector<aecp_mapping>{{0,2,2,0},{0,3,3,0}}))
        <<"an ADD's additions alone, each once, in command order";
    EXPECT_EQ(std::get<2>(calls[0]),1u)<<"the store takes the edit before the map moves";
    EXPECT_TRUE(same_rows(m,{{0,1,1,0},{0,2,2,0},{0,3,3,0}}));
    calls.clear();edit_map(45,14,{{0,3,3,0},{0,1,1,0},{0,3,3,0}},0);
    ASSERT_EQ(calls.size(),1u)<<"one store edit for the command";
    EXPECT_TRUE(std::get<0>(calls[0]))<<"a REMOVE is a removal";
    EXPECT_EQ(std::get<1>(calls[0]),(std::vector<aecp_mapping>{{0,3,3,0},{0,1,1,0}}))
        <<"a REMOVE's every distinct mapping, each once, in command order";
    EXPECT_EQ(std::get<2>(calls[0]),3u)<<"the store takes the edit before the map moves";
    EXPECT_TRUE(same_rows(m,{{0,2,2,0}}));
    calls.clear();edit_map(44,14,{{0,2,2,0},{0,2,2,0}},0);edit_map(45,14,{},0);
    EXPECT_TRUE(calls.empty())<<"an edit that changes nothing reaches no store";
}

// #923: the store's refusal is the command's answer, and nothing changes: not the map, and no notification
TEST_F(Core, AStoreRefusalIsTheAnswerAndChangesNothing)
{
    store();register_controller(CTLR+1);
    EXPECT_CALL(mock,Changed(AECP_CHANGE_MAP,_,_)).Times(2);
    for(unsigned status:{7u,11u,10u}){
        EXPECT_CALL(mock,Edit(false,14,0,_)).WillOnce(Return(status)).RetiresOnSaturation();
        auto out=edit_map(44,14,{{0,4,4,0}},status);
        EXPECT_EQ(get(out,16,2)>>11,status)<<"the store's refusal is the command's status";
        EXPECT_EQ(maps[0].count,0u)<<"refused by the store, the map keeps its rows";
        EXPECT_EQ(sent.size(),1u)<<"a refusal's response alone, no notification";
    }
    EXPECT_CALL(mock,Edit(false,14,0,_)).WillOnce(Return(0u)).RetiresOnSaturation();
    edit_map(44,14,{{0,4,4,0}},0);
    EXPECT_EQ(maps[0].count,1u);EXPECT_EQ(sent.size(),2u)<<"an accepted change is notified";
    EXPECT_CALL(mock,Edit(true,14,0,_)).WillOnce(Return(7u)).RetiresOnSaturation();
    edit_map(45,14,{{0,4,4,0}},7);
    EXPECT_EQ(maps[0].count,1u)<<"a REMOVE the store refuses keeps the mapping";
    EXPECT_CALL(mock,Edit(true,14,0,_)).WillOnce(Return(0u)).RetiresOnSaturation();
    edit_map(45,14,{{0,4,4,0}},0);EXPECT_EQ(maps[0].count,0u);
}

// #923: a command the core refuses never reaches the store
TEST_F(Core, ARefusedEditNeverReachesTheStore)
{
    store();size_t edits=0;
    ON_CALL(mock,Edit).WillByDefault([&](bool,uint16_t,uint16_t,std::vector<aecp_mapping>){++edits;return 0u;});
    edit_map(44,14,{{0,1,1,0},{0,8,4,0}},7);
    edit_map(44,14,{{0,4,4,0},{0,5,4,0}},7);
    edit_map(45,14,{{0,1,1,0}},7);
    maps[0].capacity=0;edit_map(44,14,{{0,1,1,0}},8);maps[0].capacity=input.size();
    ask(1,Bytes(16),0,CTLR+1);edit_map(44,14,{{0,1,1,0}},3);
    EXPECT_EQ(edits,0u)<<"a command the core refuses never reaches the store";
    EXPECT_EQ(maps[0].count,0u);
}

// #923: the restored maps reach the store before AECP opens. Each moved port's reset set leaves the store before any
// restored set joins it (Milan v1.2 5.3.10.1), an empty set costs no edit, and a port at its reset set reaches nothing.
TEST_F(Core, RestoredMapsReachTheStoreRemovalsFirst)
{
    store();a.open=false;
    std::array<aecp_mapping,4> in_defaults{{{0,0,0,0},{0,1,1,0},{0,2,2,0},{0,3,3,0}}};
    std::array<aecp_mapping,2> out_defaults{{{0,0,0,0},{0,1,1,0}}};
    maps[0].defaults=in_defaults.data();maps[0].default_count=4;
    maps[1].defaults=out_defaults.data();maps[1].default_count=2;
    ASSERT_TRUE(aecp_restore_defaults(&a));
    std::vector<std::tuple<bool,unsigned,std::vector<aecp_mapping>>> calls;
    ON_CALL(mock,Edit).WillByDefault([&](bool remove,uint16_t type,uint16_t,std::vector<aecp_mapping> rows){
        calls.emplace_back(remove,type,rows);return 0u;});
    aecp_restore_commit(&a);EXPECT_TRUE(calls.empty())<<"maps at their reset sets reach nothing";
    aecp_mapping in[]={{0,3,0,0},{0,2,1,0}};ASSERT_EQ(aecp_map_restore(&a,&maps[0],in,2),0u);
    aecp_mapping out[]={{0,1,1,0}};ASSERT_EQ(aecp_map_restore(&a,&maps[1],out,1),0u);
    aecp_restore_commit(&a);
    using Call=std::tuple<bool,unsigned,std::vector<aecp_mapping>>;
    ASSERT_EQ(calls.size(),4u)<<"two removals and two additions";
    EXPECT_EQ(calls[0],Call(true,14,{in_defaults.begin(),in_defaults.end()}))<<"the input port's reset set removed";
    EXPECT_EQ(calls[1],Call(true,15,{out_defaults.begin(),out_defaults.end()}))<<"the output port's reset set removed";
    EXPECT_EQ(calls[2],Call(false,14,{in,in+2}))<<"every removal before any addition";
    EXPECT_EQ(calls[3],Call(false,15,{out,out+1}))<<"every removal before any addition";
    EXPECT_TRUE(same_rows(maps[0],{in[0],in[1]}));EXPECT_TRUE(same_rows(maps[1],{out[0]}));
    // a port restored empty: its reset set removed, and no addition
    ASSERT_TRUE(aecp_restore_defaults(&a));ASSERT_EQ(aecp_map_restore(&a,&maps[0],nullptr,0),0u);
    calls.clear();aecp_restore_commit(&a);
    ASSERT_EQ(calls.size(),1u)<<"an empty set costs no edit";
    EXPECT_EQ(calls[0],Call(true,14,{in_defaults.begin(),in_defaults.end()}));
    // a port whose reset set is empty: its restored set added, and no removal
    maps[1].default_count=0;ASSERT_TRUE(aecp_restore_defaults(&a));
    ASSERT_EQ(aecp_map_restore(&a,&maps[1],out,1),0u);
    calls.clear();aecp_restore_commit(&a);
    ASSERT_EQ(calls.size(),1u)<<"an empty set costs no edit";
    EXPECT_EQ(calls[0],Call(false,15,{out,out+1}));
}

// #923: the store holds the reset set the restored formats clip (aecp_restore_settle): only its kept rows leave the
// store, a map that is that clipped set has not moved, and a port whose removal is refused keeps that clipped set.
// A row of no such stream is kept by no format.
TEST_F(Core, TheStoresResetSetIsTheClippedOne)
{
    store();a.open=false;
    std::array<aecp_mapping,5> defaults{{{0,0,0,0},{0,1,1,0},{0,2,2,0},{0,3,3,0},{0xff00,0,4,0}}};
    maps[0].defaults=defaults.data();maps[0].default_count=5;ASSERT_TRUE(aecp_restore_defaults(&a));
    auto &d=desc(5);put(d.value+74,(get(d.value+74,8)&~(uint64_t(1023)<<22))|(uint64_t(2)<<22),8);
    using Call=std::pair<bool,std::vector<aecp_mapping>>;
    std::vector<Call> calls;
    ON_CALL(mock,Edit).WillByDefault([&](bool remove,uint16_t,uint16_t,std::vector<aecp_mapping> rows){
        calls.emplace_back(remove,rows);return 0u;});
    maps[0].count=2;aecp_restore_commit(&a);
    EXPECT_TRUE(calls.empty())<<"a map that is the clipped reset set has not moved";
    aecp_mapping in[]={{0,1,0,0}};ASSERT_EQ(aecp_map_restore(&a,&maps[0],in,1),0u);
    calls.clear();aecp_restore_commit(&a);
    EXPECT_EQ(calls,(std::vector<Call>{{true,{defaults[0],defaults[1]}},{false,{in[0]}}}))
        <<"only the clipped reset set's rows leave the store";
    // a stream descriptor too short for a format keeps none of its rows
    auto length=d.length;maps[0].count=0;d.length=81;calls.clear();aecp_restore_commit(&a);d.length=length;
    EXPECT_TRUE(calls.empty())<<"a stream too short for a format keeps no row";
    // a map shorter, longer or other than the clipped set has moved
    for(auto rows:std::vector<std::vector<aecp_mapping>>{{defaults[0]},{defaults[0],defaults[1],in[0]},
                                                         {defaults[0],in[0]}}){
        std::copy(rows.begin(),rows.end(),maps[0].rows);maps[0].count=rows.size();
        calls.clear();aecp_restore_commit(&a);
        EXPECT_EQ(calls,(std::vector<Call>{{true,{defaults[0],defaults[1]}},{false,rows}}))
            <<"a map shorter, longer or other than the clipped reset set has moved";
    }
    // the store refuses the removal: the port keeps what the store holds, the clipped reset set, and adds nothing
    ON_CALL(mock,Edit).WillByDefault([&](bool remove,uint16_t,uint16_t,std::vector<aecp_mapping> rows){
        calls.emplace_back(remove,rows);return remove?7u:0u;});
    maps[0].rows[0]=in[0];maps[0].count=1;calls.clear();aecp_restore_commit(&a);
    EXPECT_EQ(calls,(std::vector<Call>{{true,{defaults[0],defaults[1]}}}))<<"a refused removal adds nothing";
    EXPECT_TRUE(same_rows(maps[0],{defaults[0],defaults[1]}))
        <<"a refused removal keeps the clipped reset set the store holds";
}

// #923: a port the store refuses keeps what the store holds: its reset set where the removal is refused; else its
// reset set added back, or none where the store refuses that too. The other ports go on.
TEST_F(Core, ARefusedRestoreKeepsWhatTheStoreHolds)
{
    store();a.open=false;
    std::array<aecp_mapping,2> defaults{{{0,0,0,0},{0,1,1,0}}};
    for(auto &m:maps){m.defaults=defaults.data();m.default_count=2;}
    aecp_mapping in[]={{0,2,0,0}},out[]={{0,2,2,0}};
    std::vector<aecp_mapping> reset(defaults.begin(),defaults.end()),none,restored_in{in[0]},restored_out{out[0]};
    auto restore=[&]{
        ASSERT_TRUE(aecp_restore_defaults(&a));
        ASSERT_EQ(aecp_map_restore(&a,&maps[0],in,1),0u);ASSERT_EQ(aecp_map_restore(&a,&maps[1],out,1),0u);
    };
    restore();
    {
        testing::InSequence order;
        EXPECT_CALL(mock,Edit(true,14,0,reset)).WillOnce(Return(7u));
        EXPECT_CALL(mock,Edit(true,15,0,reset)).WillOnce(Return(0u));
        EXPECT_CALL(mock,Edit(false,15,0,restored_out)).WillOnce(Return(0u));
    }
    aecp_restore_commit(&a);
    EXPECT_TRUE(same_rows(maps[0],reset))<<"a refused removal keeps the reset set the store holds";
    EXPECT_TRUE(same_rows(maps[1],restored_out))<<"the other ports go on";
    testing::Mock::VerifyAndClearExpectations(&mock);
    for(unsigned back:{0u,10u}){
        restore();
        {
            testing::InSequence order;
            EXPECT_CALL(mock,Edit(true,14,0,reset)).WillOnce(Return(0u));
            EXPECT_CALL(mock,Edit(true,15,0,reset)).WillOnce(Return(0u));
            EXPECT_CALL(mock,Edit(false,14,0,restored_in)).WillOnce(Return(7u));
            EXPECT_CALL(mock,Edit(false,14,0,reset)).WillOnce(Return(back));
            EXPECT_CALL(mock,Edit(false,15,0,restored_out)).WillOnce(Return(0u));
        }
        aecp_restore_commit(&a);
        if(back==0u){EXPECT_TRUE(same_rows(maps[0],reset))<<"a refused addition puts the reset set back";}
        else{EXPECT_TRUE(same_rows(maps[0],none))<<"a refused put-back leaves the store's empty port empty";}
        EXPECT_TRUE(same_rows(maps[1],restored_out))<<"the other ports go on";
        testing::Mock::VerifyAndClearExpectations(&mock);
    }
}

// #923: nothing reaches a store with no edit port, or from an open core, from inside a port, or of another
// configuration; a port past a page of mappings keeps its reset set.
TEST_F(Core, TheRestoreCommitsOnlyAClosedCoresMapsInForce)
{
    a.open=false;
    std::array<aecp_mapping,1> defaults{{{0,0,0,0}}};maps[0].defaults=defaults.data();maps[0].default_count=1;
    ASSERT_TRUE(aecp_restore_defaults(&a));maps[0].count=0;
    aecp_restore_commit(&a);EXPECT_EQ(maps[0].count,0u)<<"no store: nothing changes";
    store();size_t edits=0;
    ON_CALL(mock,Edit).WillByDefault([&](bool,uint16_t,uint16_t,std::vector<aecp_mapping>){++edits;return 0u;});
    maps[0].configuration=1;aecp_restore_commit(&a);maps[0].configuration=0;
    EXPECT_EQ(edits,0u)<<"a map of another configuration is not committed";
    aecp_open(&a);aecp_restore_commit(&a);a.open=false;
    EXPECT_EQ(edits,0u)<<"an open core commits no restored map";
    maps[0].capacity=AECP_MAP_PAGE+1u;aecp_restore_commit(&a);
    EXPECT_EQ(edits,0u)<<"a port past a page reaches no store";
    EXPECT_TRUE(same_rows(maps[0],{defaults[0]}))<<"a port past a page keeps its reset set";
    maps[0].capacity=input.size();aecp_open(&a);
    auto reentries=a.reentries;
    EXPECT_CALL(mock,Edit(true,14,0,_)).WillOnce([&](bool,uint16_t,uint16_t,std::vector<aecp_mapping>){
        aecp_restore_commit(&a);return 0u;});
    edit_map(45,14,{{0,0,0,0}},0);
    EXPECT_EQ(a.reentries,reentries+1)<<"the restore's commit from inside a port is refused";
}

// #924: SET_CONFIGURATION of an index at or past configurations_count names no CONFIGURATION descriptor and answers
// NO_SUCH_DESCRIPTOR with the index in force (IEEE 1722.1-2021 7.4.7.1, Table 7-141), as the fabric processor does.
TEST_F(Core, SetConfigurationOutOfRangeIsNoSuchDescriptor)
{
    for(unsigned index:{1u,2u,0xffffu}){
        Bytes b(4);put(b,2,index,2);auto out=ask(6,b,2);
        EXPECT_EQ(get(out,16,2)>>11,2u)<<"an index past configurations_count names no CONFIGURATION descriptor";
        EXPECT_EQ(get(out,40,2),0u)<<"answered with the index in force";
    }
    EXPECT_EQ(a.configuration,0u);
    model.configurations=2;Bytes b(4);put(b,2,1,2);ask(6,b);EXPECT_EQ(a.configuration,1u)<<"an index in range is taken";
    put(b,2,2,2);auto out=ask(6,b,2);EXPECT_EQ(get(out,40,2),1u)<<"answered with the index in force";
    put(b,2,0,2);ask(6,b);
}

// #924: SET_STREAM_INFO takes the 48-octet IEEE 1722.1-2013 body, whose fields end at stream_vlan_id, as it takes the
// 2021 body, with the same refusals in the same order, and answers it in the 84-octet 2021 form; a body of any other
// length short of 84 octets is refused.
TEST_F(Core, SetStreamInfoTakesTheEarlierBodyOf48Octets)
{
    EXPECT_CALL(mock,Changed(AECP_CHANGE_LATENCY,6,0)).Times(1);
    auto b=target(6,0,48);put(b,4,0x20000000,4);put(b,24,654321,4);
    auto out=ask(14,b);
    EXPECT_EQ(get(out,16,2)>>11,0u)<<"the 48-octet body is taken";
    EXPECT_EQ(out.size(),38u+84u)<<"answered in the 2021 form";
    EXPECT_EQ(get(out,42,4)&0x20000000u,0x20000000u)<<"MSRP_ACC_LAT_VALID answered";
    EXPECT_EQ(get(out,62,4),654321u)<<"its latency answered";
    EXPECT_EQ(get(ask(15,target(6,0)),62,4),654321u)<<"its latency taken";
    put(b,0,5,2);ask(14,b,11);put(b,0,6,2);
    put(b,4,0x22000000,4);ask(14,b,11);put(b,4,0x20000000,4);
    put(b,24,0x80000000,4);ask(14,b,7);put(b,24,654321,4);
    streaming=true;ask(14,b,12);streaming=false;
    put(b,2,65535,2);ask(14,b,2);
    for(size_t size:{4u,47u,49u,60u,83u}){
        auto refused=target(6,0,size);if(size>=8)put(refused,4,0x20000000,4);
        out=ask(14,refused,7);
        EXPECT_EQ(get(out,16,2)>>11,7u)<<"a body between 48 and 84 octets, or short of 48, is refused";
    }
}

TEST_F(Core, InitRefusalsAndClosedService)
{
    auto original=cfg;
    for(unsigned n:{0,3}){cfg.interfaces=n;EXPECT_FALSE(aecp_init(&a,&cfg,&ports));}cfg=original;
    model.count=0;EXPECT_FALSE(aecp_init(&a,&cfg,&ports));model.count=descriptors.size();
    model.configurations=0;EXPECT_FALSE(aecp_init(&a,&cfg,&ports));model.configurations=1;
    auto&d=desc(0);d.type=65535;EXPECT_FALSE(aecp_init(&a,&cfg,&ports));d.type=0;
    d.length=311;EXPECT_FALSE(aecp_init(&a,&cfg,&ports));d.length=312;
    put(d.value+310,1,2);EXPECT_FALSE(aecp_init(&a,&cfg,&ports));put(d.value+310,0,2);
    maps[0].default_count=65;EXPECT_FALSE(aecp_init(&a,&cfg,&ports));maps[0].default_count=0;
    EXPECT_TRUE(aecp_init(&a,&cfg,&ports));EXPECT_FALSE(aecp_ready(&a));EXPECT_FALSE(aecp_poll(&a));
    auto p=command(2);aecp_rx(&a,0,p.data(),p.size());EXPECT_TRUE(sent.empty());
}

TEST_F(Core, EntityAvailableIndexUsesTheIngressObservation)
{
    for(unsigned interface=0;interface<AECP_TEST_INTERFACES;++interface){
        EXPECT_CALL(mock,AvailableIndex(interface)).WillOnce(Return(0x12345678u+interface));
        auto out=ask(4,Bytes(8),0,CTLR,interface);
        EXPECT_EQ(get(out,78,4),0x12345678u+interface)<<"ENTITY reads current ADP available index";
        EXPECT_EQ(get(desc(0).value+36,4),0u)<<"observation does not mutate image-backed storage";
    }
}

TEST_F(Core, NonAemMessageTypesFollowTheirOwnContracts)
{
    for(unsigned interface=0;interface<AECP_TEST_INTERFACES;++interface){
        for(unsigned msg:{2u,4u,8u}){
            // Nonzero type-specific fields expose accidental AEM decoding.
            auto request=command(0xc123,Bytes{0xa5,0,0x12,0x34,0xde,0xad},CTLR,interface,msg);
            if(msg==8)put(request,36,2,2);
            sent.clear();room=false;aecp_rx(&a,interface,request.data(),request.size());drain();
            EXPECT_TRUE(sent.empty());room=true;drain();ASSERT_EQ(sent.size(),1u);
            const auto &reply=sent[0].second;
            EXPECT_EQ(sent[0].first,interface);EXPECT_EQ(reply[15],msg+1)<<"type-specific response";
            EXPECT_EQ(get(reply,16,2)>>11,1u)<<"unsupported protocol returns NOT_IMPLEMENTED";
            EXPECT_EQ(get(reply,16,2)&2047,reply.size()-26);
            EXPECT_EQ(get(reply,0,6),CMAC);EXPECT_EQ(get(reply,6,6),MAC+interface);
            EXPECT_TRUE(std::equal(reply.begin()+18,reply.begin()+36,request.begin()+18));
            if(msg==8){
                EXPECT_EQ(reply.size(),42u)<<"HDCP refusal contains no data";
                EXPECT_EQ(get(reply,36,2),0u)<<"HDCP refusal clears data length";
                EXPECT_EQ(reply[38],0xa5);EXPECT_EQ(reply[39],0u);
                EXPECT_EQ(get(reply,40,2),0x1234u)<<"HDCP preserves fragment offset";
            }else EXPECT_EQ(Bytes(reply.begin()+36,reply.end()),Bytes(request.begin()+36,request.end()));
        }
    }
    for(unsigned msg:{3u,5u,7u,9u,10u,11u,12u,13u,14u,15u}){
        auto request=command(0,Bytes(8),CTLR,0,msg);sent.clear();unsigned before=a.ignored;
        aecp_rx(&a,0,request.data(),request.size());drain();
        EXPECT_TRUE(sent.empty())<<"reserved, extended and unrequested responses are ignored";
        EXPECT_EQ(a.ignored,before+1);
    }
    for(unsigned bytes=0;bytes<4;++bytes){
        auto request=command(0,Bytes(bytes),CTLR,0,8);unsigned before=a.malformed;
        aecp_rx(&a,0,request.data(),request.size());drain();EXPECT_TRUE(sent.empty());
        EXPECT_EQ(a.malformed,before+1)<<"HDCP requires its complete fixed header";
    }
}

TEST_F(Core, MilanVendorCommandsAndRefusals)
{
    auto mvu=[this](unsigned cmd,Bytes value={},bool protocol=true,unsigned status=0){
        Bytes body={0xc5,0x0a,0xc1,0,0,0,0,0};put(body,4,cmd,2);body.insert(body.end(),value.begin(),value.end());
        auto p=command(protocol?0x001b:0x001c,body,CTLR,0,6);sent.clear();aecp_rx(&a,0,p.data(),p.size());drain();
        EXPECT_EQ(sent.size(),1u);auto out=sent.front().second;
        EXPECT_EQ(out[15],7u);EXPECT_EQ(get(out,16,2)>>11,status);EXPECT_EQ(get(out,16,2)&0x7ff,out.size()-26);
        return out;
    };
    auto out=mvu(0);ASSERT_EQ(out.size(),58u);EXPECT_EQ(get(out,46,4),1u);
    EXPECT_EQ(get(out,50,4),0u);EXPECT_EQ(get(out,54,4),0u);
    out=mvu(2);ASSERT_EQ(out.size(),54u);EXPECT_EQ(get(out,46,8),0u);
    Bytes value={1,2,3,4,5,6,7,8};out=mvu(1,value);EXPECT_EQ(get(out,46,8),0x0102030405060708u);
    mvu(1,value);out=mvu(2);EXPECT_EQ(get(out,46,8),0x0102030405060708u);
    mvu(1,Bytes(8),true,1);mvu(1,{},true,1);mvu(3,{},true,1);mvu(0,{},false,1);
    a.locked=true;a.lock_owner=CTLR+1;mvu(1,value,true,1);a.locked=false;
    for(Bytes body:std::vector<Bytes>{{},{0xc5,0x0a,0xc2,0,0,0,0,0}}){
        auto p=command(0x001b,body,CTLR,0,6);sent.clear();aecp_rx(&a,0,p.data(),p.size());drain();
        ASSERT_EQ(sent.size(),1u);EXPECT_EQ(get(sent[0].second,16,2)>>11,1u);
    }
}

TEST_F(Core, GroupNameDoesNotOverwriteFirmwareVersion)
{
    auto before=Bytes(desc(0).value,desc(0).value+312);
    auto b=target(0,0,72);put(b,4,1,2);std::fill(b.begin()+8,b.end(),0x55);ask(16,b);
    auto expected=before;std::fill(expected.begin()+180,expected.begin()+244,0x55);
    auto out=ask(4,Bytes(8));
    EXPECT_EQ(Bytes(out.begin()+42,out.end()),expected)<<"IEEE Table 7-2 group_name changes only bytes 180 through 243";
}

TEST_F(Core, NotificationBackpressureAndLatestCompletion)
{
    register_controller(CTLR);register_controller(CTLR+1);sent.clear();
    unsigned accepted=0;
    ON_CALL(mock,Send).WillByDefault([this,&accepted](unsigned i,const uint8_t*p,size_t n,uint32_t c){
        if(accepted++==1)return false;
        sent.emplace_back(i,Bytes(p,p+n));completions.push_back(c);return true;
    });
    auto p=command(1,Bytes(16));aecp_rx(&a,0,p.data(),p.size());
    EXPECT_TRUE(aecp_poll(&a));EXPECT_FALSE(aecp_ready(&a));EXPECT_EQ(sent.size(),1u);drain();
    ASSERT_EQ(sent.size(),2u);EXPECT_EQ(get(sent[1].second,26,8),CTLR+1)<<"requester is excluded";
    auto s=command(34,target(5,0));aecp_rx(&a,0,s.data(),s.size());aecp_start_done(&a,true,false);drain();
    aecp_changed(&a,5,0,8);aecp_poll(&a);aecp_poll(&a);auto old=completions.front(),latest=completions.back();
    completions.clear();aecp_changed(&a,5,0,8);ms=5000;aecp_tx_complete(&a,old,0);
    size_t count=sent.size();aecp_poll(&a);aecp_poll(&a);
    EXPECT_EQ(sent.size(),count)<<"an old completion cannot release a newer copy";
    aecp_tx_complete(&a,latest,5000);ms=6006;drain();EXPECT_EQ(sent.size(),count);
    ms=6007;drain();EXPECT_EQ(sent.size(),count+2);
}

// IEEE 1722.1-2021 7.4.43 (#871): a composition without a reset port answers
// REBOOT NOT_IMPLEMENTED, as it did before, and stays in service.
TEST_F(Core, RebootIsNotImplementedWithoutAResetPort)
{
    auto out=ask(42,target(0,0),1);
    EXPECT_EQ(get(out,16,2)>>11,1u)<<"REBOOT without a reset port is NOT_IMPLEMENTED";
    EXPECT_EQ(Bytes(out.begin()+38,out.end()),target(0,0))<<"the refusal echoes its body";
    EXPECT_FALSE(aecp_reboot_due(&a))<<"REBOOT without a reset port resets nothing";
    ask(7,target(0,0));
}

// Figure 7-68's routes, in the processor's order: too short is BAD_ARGUMENTS,
// another type NOT_SUPPORTED (no MEMORY_OBJECT firmware image exists, 7.4.43.1),
// another ENTITY index NO_SUCH_DESCRIPTOR, and another controller's lock
// ENTITY_LOCKED (7.4.43.2). A change the platform has not applied is refused
// ENTITY_MISBEHAVING, as every change is. Each refusal is answered at cdl 16,
// notifies no one and leaves the entity in service.
TEST_F(Core, RebootRefusalsLeaveTheEntityInService)
{
    cfg.reboot=true;ASSERT_TRUE(aecp_init(&a,&cfg,&ports));aecp_open(&a);
    register_controller(CTLR+1);
    auto refused=[&](Bytes body,unsigned status,const char* what){
        auto out=ask(42,body,status);
        EXPECT_EQ(get(out,16,2)>>11,status)<<what;
        EXPECT_EQ(get(out,16,2)&0x7ff,16u)<<what<<", answered at cdl 16";
        EXPECT_EQ(sent.size(),1u)<<what<<", notifying no one";
        EXPECT_FALSE(aecp_reboot_due(&a))<<what<<", resetting nothing";
        EXPECT_FALSE(aecp_reboot_accepted(&a))<<what<<", resetting nothing";
        ask(7,target(0,0));
    };
    refused({0,0},7,"BAD_ARGUMENTS short of Figure 7-68's four bytes");
    refused(target(5,0),11,"NOT_SUPPORTED for a STREAM_INPUT");
    refused(target(11,0),11,"NOT_SUPPORTED for a MEMORY_OBJECT");
    refused(target(0,1),2,"NO_SUCH_DESCRIPTOR for another ENTITY index");
    ask(1,Bytes(16),0,CTLR+1);
    refused(target(0,0),3,"ENTITY_LOCKED under another controller's lock");
    // the processor's order: the index is judged before the lock (protocol-processor 06_aecp_engine.md 6.11)
    refused(target(0,1),2,"NO_SUCH_DESCRIPTOR for another ENTITY index under another controller's lock");
    Bytes unlock(16);put(unlock,0,1,4);ask(1,unlock,0,CTLR+1);
    ON_CALL(mock,Applied).WillByDefault(Return(false));
    refused(target(0,0),10,"ENTITY_MISBEHAVING while a change waits for the platform");
}

// 7.4.43: SUCCESS echoes {ENTITY, 0}, and every other registered controller is
// notified (7.5.2; Milan v1.2 5.4.5.2). The reset is due only once each of
// those frames has completed, and no command is taken, nor probe or
// notification started by the poll or by THE RETRY's round, after the SUCCESS.
// The lock's owner may reboot.
TEST_F(Core, RebootIsAnsweredNotifiedAndDueOnlyOnceItsFramesComplete)
{
    cfg.reboot=true;ASSERT_TRUE(aecp_init(&a,&cfg,&ports));aecp_open(&a);
    register_controller(CTLR);register_controller(CTLR+1);ask(1,Bytes(16));
    sent.clear();completions.clear();
    auto b=command(42,target(0,0));aecp_rx(&a,0,b.data(),b.size());
    EXPECT_TRUE(aecp_reboot_accepted(&a))<<"accepted at its SUCCESS, before any poll hands its frames over";
    for(unsigned n=0;n<4;++n)aecp_poll(&a);
    ASSERT_EQ(sent.size(),2u)<<"the SUCCESS response, then one notification";
    EXPECT_TRUE(aecp_reboot_accepted(&a))<<"accepted at its SUCCESS, so the platform takes no frame";
    const auto &r=sent[0].second,&u=sent[1].second;
    EXPECT_EQ(get(r,16,2)>>11,0u)<<"a REBOOT of ENTITY 0 by the lock's owner is SUCCESS";
    EXPECT_EQ(get(r,36,2),42u)<<"the response is solicited";
    EXPECT_EQ(Bytes(r.begin()+38,r.end()),target(0,0))<<"the response echoes Figure 7-68's fields";
    EXPECT_EQ(get(u,36,2),0x8000u|42u)<<"the notification is unsolicited";
    EXPECT_EQ(get(u,26,8),CTLR+1)<<"the requester is not notified";
    EXPECT_EQ(Bytes(u.begin()+38,u.end()),target(0,0))<<"the notification echoes Figure 7-68's fields";
    EXPECT_FALSE(aecp_reboot_due(&a))<<"not due before the response has left";
    const uint32_t response=completions[0];
    aecp_tx_complete(&a,completions[0],ms);aecp_poll(&a);
    EXPECT_FALSE(aecp_reboot_due(&a))<<"not due before the notification has left";
    aecp_tx_complete(&a,completions[1],ms);
    EXPECT_TRUE(aecp_reboot_due(&a))<<"due once every frame of the REBOOT has completed";
    sent.clear();auto read=command(4,Bytes(8));aecp_rx(&a,0,read.data(),read.size());drain();
    EXPECT_TRUE(sent.empty())<<"no command is taken after a REBOOT's SUCCESS";
    EXPECT_EQ(a.busy_drops,1u)<<"no command is taken after a REBOOT's SUCCESS";
    ms=120000;drain();
    EXPECT_TRUE(sent.empty())<<"no probe or notification is started after a REBOOT's SUCCESS";
    aecp_changed(&a,5,0,8);aecp_retry(&a,4,1000000);drain();
    EXPECT_TRUE(sent.empty())<<"THE RETRY's round starts no notification after a REBOOT's SUCCESS";
    EXPECT_TRUE(aecp_reboot_due(&a))<<"due once every frame of the REBOOT has completed";
    aecp_tx_complete(&a,response,ms);
    EXPECT_TRUE(aecp_reboot_due(&a))<<"an older completion does not hold the reset back";
    const uint32_t reentries=a.reentries;
    EXPECT_CALL(mock,Now).WillOnce([this]{
        EXPECT_FALSE(aecp_reboot_due(&a))<<"a port's call cannot read the release";return ms;});
    aecp_poll(&a);
    EXPECT_EQ(a.reentries,reentries+1u)<<"a port's call cannot read the release";
}

TEST_F(Core, DescriptorAndObservationBoundaryFailures)
{
    auto&d=desc(5);d.length=AECP_FRAME_BYTES;auto b=Bytes(8);put(b,4,5,2);ask(4,b,8);d.length=154;
    put(d.value+126,2,2);ask(15,target(5,0),10);put(d.value+126,0,2);
    d.length=127;ask(15,target(5,0),10);ask(41,target(5,0));d.length=154;
    auto&av=desc(9);rekey([&]{av.index=AECP_TEST_INTERFACES;});
    ask(39,target(9,av.index),10);rekey([&]{av.index=0;});
    ON_CALL(mock,Path).WillByDefault([](unsigned,uint16_t,uint64_t*,size_t,size_t*n){*n=65;return true;});
    ask(40,Bytes(4),10);
    auto p=command(4,Bytes(8));p[15]=1;put(p,26,ENTITY,8);aecp_rx(&a,0,p.data(),p.size());
    EXPECT_GT(a.ignored,0u);
}

#ifdef AECP_TEST_MAILBOX
namespace {
struct Mailbox : Core {
    mbx_model fabric{};
    aecp_mbx adapter{};
    ctrl_loop loop{};
    void SetUp() override {
        Core::SetUp();mbx_model_reset(&fabric);mbx_model_bind(&fabric,nullptr,nullptr);
        ctrl_loop_init(&loop);
        ASSERT_TRUE(aecp_mbx_init(&adapter,&cfg,&ports,6));
        ASSERT_TRUE(aecp_mbx_attach(&adapter,&loop));
        uint64_t mac[MBX_N_IF];for(unsigned i=0;i<MBX_N_IF;++i)mac[i]=MAC+i;
        ASSERT_TRUE(ctrl_loop_open(&loop,ENTITY,mac));aecp_mbx_open(&adapter);
    }
    void service(unsigned count=10){for(unsigned n=0;n<count;++n)(void)ctrl_loop_service(&loop);}
    void receive(unsigned cmd,Bytes body={},uint64_t id=CTLR,unsigned interface=0) {
        auto p=command(cmd,body,id,interface);
        ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),interface));service();
    }
};
}

TEST_F(Mailbox, EveryInterfaceAndObservationPort)
{
    for(unsigned i=0;i<MBX_N_IF;++i){
        for(auto [cmd,type]:std::vector<std::array<unsigned,2>>{{15,5},{39,9},{40,0},{41,5},{24,26}}){
            auto b=target(type,0,cmd==24?5:4);uint32_t before=fabric.tx_sent;
            receive(cmd,b,CTLR,i);ASSERT_EQ(fabric.tx_sent,before+1);
            auto p=mbx_model_tx_frame(&fabric,before);ASSERT_NE(p,nullptr);EXPECT_EQ(p->interface,i);
            EXPECT_EQ(get(p->bytes+16,2)>>11,0u);
            mbx_model_advance_ms(&fabric,5);
        }
        receive(36,{},CTLR+i,i);mbx_model_advance_ms(&fabric,5);
    }
    EXPECT_EQ(fabric.ch[MBX_CH_AECP].tx_err,0u);EXPECT_EQ(fabric.bus_err,0u);
    EXPECT_EQ(adapter.completion_count,0u);
}

TEST_F(Mailbox, OutputTailStartsCounterSpacingAfterAStall)
{
    receive(36);uint32_t before=fabric.tx_sent;
    mbx_model_tx_pause(&fabric,true);aecp_changed(&adapter.core,5,0,8);service();
    EXPECT_EQ(fabric.tx_sent,before);EXPECT_GT(adapter.completion_count,0u);
    mbx_model_advance_ms(&fabric,5000);aecp_changed(&adapter.core,5,0,8);service();
    EXPECT_EQ(fabric.tx_sent,before)<<"queued counters do not count as departed frames";
    mbx_model_tx_pause(&fabric,false);service();ASSERT_EQ(fabric.tx_sent,before+1);
    uint32_t departure=mbx_model_tx_frame(&fabric,before)->now_ms;
    mbx_model_advance_ms(&fabric,1006);service();EXPECT_EQ(fabric.tx_sent,before+1);
    mbx_model_advance_ms(&fabric,1);service();ASSERT_EQ(fabric.tx_sent,before+2);
    EXPECT_EQ(mbx_model_tx_frame(&fabric,before+1)->now_ms-departure,1007u)<<"a full second on the line, wherever in its millisecond the first left";
    EXPECT_EQ(adapter.completion_count,0u);
}

// #1234: a frame can leave between any two of the firmware's reads. The clock reads one more millisecond by then.
TEST_F(Mailbox, CounterSpacingHoldsWhereverBetweenTwoReadsTheFrameLeaves)
{
    struct Leave { mbx_model *fabric; unsigned reads; } leave{&fabric,0};
    auto after_read=[](void *ctx,bool write,uint32_t,uint32_t){
        auto &l=*static_cast<Leave*>(ctx);
        if(write||l.reads==0||--l.reads!=0)return;
        mbx_model_advance_ms(l.fabric,1);mbx_model_tx_pause(l.fabric,false);
    };
    unsigned within=0;
    for(unsigned read=1;read<=100;++read){
        mbx_model_advance_ms(&fabric,2000);receive(36); // each time, or the controller is probed after 30 s
        mbx_model_tx_pause(&fabric,true);
        const uint32_t before=fabric.tx_sent;aecp_changed(&adapter.core,5,0,8);service();
        ASSERT_EQ(fabric.tx_sent,before);
        leave.reads=read;mbx_host_trace(after_read,&leave);service();mbx_host_trace(nullptr,nullptr);
        within+=leave.reads==0;
        if(leave.reads!=0)mbx_model_tx_pause(&fabric,false);
        ASSERT_EQ(fabric.tx_sent,before+1);
        const uint32_t left=mbx_model_tx_frame(&fabric,before)->now_ms;
        aecp_changed(&adapter.core,5,0,8);service();
        for(unsigned n=0;n<1100&&fabric.tx_sent==before+1;++n){mbx_model_advance_ms(&fabric,1);service();}
        ASSERT_EQ(fabric.tx_sent,before+2);
        EXPECT_GE(mbx_model_tx_frame(&fabric,before+1)->now_ms-left,1007u)<<"the frame before left after read "<<read;
    }
    EXPECT_GT(within,20u)<<"the frame left between two reads of the service passes";
}

TEST_F(Mailbox, TimerIdentityAndAttachRefusals)
{
    receive(1,Bytes(16));uint16_t tag=adapter.tag;
    mbx_event e{};e.type=MBX_EV_TYPE_TIMER;e.timer_slot=6;e.timer_tag=tag-1;
    loop.sinks[0].fn(loop.sinks[0].ctx,&e);EXPECT_EQ(adapter.stale_expiries,1u);
    e.timer_tag=tag;e.timer_slot=7;loop.sinks[0].fn(loop.sinks[0].ctx,&e);
    e.type=MBX_EV_TYPE_GM;loop.sinks[0].fn(loop.sinks[0].ctx,&e);
    mbx_model_advance_ms(&fabric,60000);service();EXPECT_FALSE(adapter.core.locked);
    EXPECT_FALSE(aecp_mbx_attach(&adapter,&loop));
    ctrl_loop full{};ctrl_loop_init(&full);full.n_sinks=CTRL_LOOP_MAX_SINKS;
    EXPECT_FALSE(aecp_mbx_attach(&adapter,&full));full.n_sinks=0;full.n_polls=CTRL_LOOP_MAX_POLLS;
    EXPECT_FALSE(aecp_mbx_attach(&adapter,&full));
    full.n_polls=0;ASSERT_TRUE(ctrl_loop_set_retry(&full,[](void*,uint32_t){return false;},[](void*){return false;},nullptr));
    EXPECT_FALSE(aecp_mbx_attach(&adapter,&full))<<"attach is refused when the loop has a retry client";
    EXPECT_TRUE(full.n_sinks==0u&&full.n_polls==0u&&full.rx[MBX_CH_AECP].fn==nullptr)<<"and binds nothing";
    aecp_mbx other{};EXPECT_FALSE(aecp_mbx_init(&other,&cfg,&ports,MBX_N_TIMERS));
    auto bad=cfg;bad.interfaces=MBX_N_IF+1;EXPECT_FALSE(aecp_mbx_init(&other,&bad,&ports,0));
    bad=cfg;bad.interfaces=0;EXPECT_FALSE(aecp_mbx_init(&other,&bad,&ports,0));
}

// THE RETRY (#665, ctrl_loop.h): a due change-notice retry is held by the adapter's poll and its timer's sink, which
// arm no timer for it and report it owed, and is tried only in a round: the pass given whole after an ordinary one, or
// a pass that took nothing.
TEST_F(Mailbox, RetryWaitsForARoundsPass)
{
    unsigned reads=0;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){++reads;*v={};return false;});
    EXPECT_TRUE(adapter.core.retry_hold)<<"the adapter holds the core's due retries";
    aecp_changed(&adapter.core,5,0,1);service();
    const unsigned first=reads;ASSERT_GT(first,0u);
    ASSERT_NE(events[&desc(5)-descriptors.data()].retry_pending,0u);
    ASSERT_TRUE(adapter.armed);
    // the retry comes due at 1 ms: its timer's event and a record are taken by one pass, which holds it
    auto p=command(36);
    mbx_model_advance_ms(&fabric,1);ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));
    const unsigned taken=loop.stats.events;
    (void)ctrl_loop_service(&loop);
    EXPECT_EQ(loop.stats.events,taken+1u)<<"a held retry arms no timer";
    EXPECT_EQ(reads,first)<<"a pass that takes the retry's timer and a record does not try it";
    ASSERT_EQ(adapter.completion_count,0u);
    EXPECT_TRUE(loop.polls[0].fn(loop.polls[0].ctx))<<"a held retry is reported owed";
    const unsigned passes=loop.stats.retry_passes;
    mbx_timer_arm(0,0x100u,mbx_now_ms());mbx_model_advance_ms(&fabric,0);
    const unsigned before=loop.stats.events;
    EXPECT_NE(ctrl_loop_service(&loop),0u);
    EXPECT_EQ(loop.stats.retry_passes,passes+1u);
    EXPECT_GT(reads,first)<<"the pass after is its round's though input waits";
    EXPECT_EQ(loop.stats.events,before)<<"and takes none of it";
    EXPECT_TRUE(adapter.armed&&adapter.deadline==mbx_now_ms()+2u)<<"and arms the timer for its next retry";
    (void)ctrl_loop_service(&loop);
    EXPECT_EQ(loop.stats.events,before+1u)<<"(the next pass takes the event it held off)";
    // due again two milliseconds on, beside a record: held again, and tried by the next round
    const unsigned second=reads;
    mbx_model_advance_ms(&fabric,2);ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));
    (void)ctrl_loop_service(&loop);
    EXPECT_EQ(reads,second)<<"a retry due again is held again";
    service();EXPECT_GT(reads,second)<<"(and tried by the next round)";
    EXPECT_EQ(fabric.ch[MBX_CH_AECP].tx_err,0u);EXPECT_EQ(fabric.bus_err,0u);
}

// THE RETRY (#665, ctrl_loop.h): under input that leaves no pass empty, a held retry waits beside it for one ordinary
// pass, whose poll holds it, and the next pass is given whole to its round and takes no input.
TEST_F(Mailbox, HeldRetryTakesThePassGivenWhole)
{
    unsigned reads=0;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){++reads;*v={};return false;});
    aecp_changed(&adapter.core,5,0,1);service();
    const unsigned first=reads;ASSERT_GT(first,0u);ASSERT_TRUE(adapter.armed);
    mbx_model_advance_ms(&fabric,adapter.deadline-mbx_now_ms());
    // an event before every pass: no pass takes nothing
    mbx_timer_arm(0,0x200u,mbx_now_ms());mbx_model_advance_ms(&fabric,0);
    const unsigned taken=loop.stats.events;
    EXPECT_NE(ctrl_loop_service(&loop),0u);
    EXPECT_GT(loop.stats.events,taken)<<"(the pass takes its input)";
    EXPECT_EQ(reads,first)<<"a held retry waits beside the input of the pass that holds it";
    mbx_timer_arm(0,0x2ffu,mbx_now_ms());mbx_model_advance_ms(&fabric,0);
    const unsigned events=loop.stats.events,rounds=loop.stats.retry_passes;
    EXPECT_NE(ctrl_loop_service(&loop),0u)<<"the round's pass asks for the next pass at once";
    EXPECT_GT(reads,first)<<"then the next pass tries it though input waits";
    EXPECT_EQ(loop.stats.events,events)<<"a pass of its own, which takes no input";
    EXPECT_EQ(loop.stats.retry_passes,rounds+1u)<<"counted as a round";
    EXPECT_TRUE(adapter.armed&&adapter.deadline==mbx_now_ms()+2u)<<"its round arms the timer for the next retry";
    (void)ctrl_loop_service(&loop);
    EXPECT_EQ(loop.stats.events,events+1u)<<"the next pass takes the input it held off";
    EXPECT_EQ(fabric.ch[MBX_CH_AECP].tx_err,0u);EXPECT_EQ(fabric.bus_err,0u);
}

// A round fills what its pass has left (THE RETRY, aecp_mbx.h): what the pass keeps, then a notice's stated cost each.
TEST_F(Mailbox, ARoundFillsWhatItsPassHasLeft)
{
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){*v={};return true;});
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){*v={};return true;});
    ON_CALL(mock,Counters).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_counters*v){*v={};return true;});
    ON_CALL(mock,Path).WillByDefault([&](unsigned,uint16_t,uint64_t*,size_t,size_t*n){*n=0;return true;});
    receive(0);service();
    for(const auto &d:descriptors)aecp_changed(&adapter.core,d.type,d.index,15u);
    const auto built=[&](unsigned left){
        const uint32_t before=adapter.core.tx_cookie;
        static_cast<void>(loop.retry(loop.retry_ctx,left));
        return adapter.core.tx_cookie-before;
    };
    loop.retry_firm=true;
    EXPECT_EQ(built(0u),0u)<<"a pass with nothing left builds none";
    EXPECT_EQ(built(AECP_NOTICE_US),0u)<<"nor one with a notice's time and no cold round's";
    EXPECT_EQ(built(AECP_ROUND_COLD_US+AECP_NOTICE_US-1u),0u)<<"nor one with a microsecond less than both";
    EXPECT_EQ(built(AECP_ROUND_COLD_US+AECP_NOTICE_US),1u)<<"a notice's room builds one";
    EXPECT_EQ(built(AECP_ROUND_COLD_US+2u*AECP_NOTICE_US),2u)<<"and two's two";
    EXPECT_TRUE(loop.retry_queued)<<"the loop knows notices are queued";
    // beside records a round yields, and one that builds spends a yield
    loop.backlog=true;loop.retry_firm=false;adapter.yields=0;
    EXPECT_EQ(built(AECP_ROUND_COLD_US+AECP_ROUND_YIELD_NOTICES*AECP_NOTICE_US),AECP_ROUND_YIELD_NOTICES)<<"a round beside records builds its yield";
    EXPECT_EQ(adapter.yields,1u)<<"and spends one";
    loop.retry_firm=false;
    EXPECT_EQ(built(AECP_ROUND_COLD_US+2u*AECP_NOTICE_US),AECP_ROUND_YIELD_NOTICES)<<"however much of the pass is left";
    loop.retry_firm=false;
    const unsigned spent=adapter.yields;
    EXPECT_EQ(built(0u),0u);
    EXPECT_EQ(adapter.yields,spent)<<"a round that built nothing spends none";
    loop.retry_firm=true;
    EXPECT_EQ(built(AECP_ROUND_COLD_US+2u*AECP_NOTICE_US),2u)<<"firm, it fills its pass beside records too";
    if(AECP_ROUND_FIRM_NOTICES<AECP_NOTICES_MOST){
        // room for one notice past the cap, whatever the stated costs: at 8x8/2if a share's room is 4.97 notices at a
        // 185 us cold start (#665), so CTRL_LOOP_SHARE_US alone no longer tells the cap from the pass's room
        EXPECT_EQ(built(AECP_ROUND_COLD_US+(AECP_ROUND_FIRM_NOTICES+1u)*AECP_NOTICE_US),AECP_ROUND_FIRM_NOTICES)
            <<"firm, it stops at its cap beside records";
    }
    loop.backlog=false;loop.retry_firm=true;
    for(unsigned n=0;n<AECP_NOTICES_MOST&&built(CTRL_LOOP_SHARE_US)!=0u;++n){}
    EXPECT_EQ(adapter.yields,0u)<<"a queue served to its end starts the next with them all";
    EXPECT_FALSE(loop.retry_queued)<<"and the loop knows none is queued";
}

// A round tries a port once (AECP_ROUND_PORTS, aecp.h): a port that refused refuses the rest of the round, and what it
// skipped stays due, so the next round tries the next of them.
TEST_F(Mailbox, ARoundTriesAPortOnceAndItsNextRoundTheNext)
{
    unsigned reads=0;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){++reads;*v={};return false;});
    receive(0);service();
    aecp_changed(&adapter.core,5,0,1u);aecp_changed(&adapter.core,6,0,1u);
    reads=0;
    EXPECT_TRUE(loop.retry(loop.retry_ctx,CTRL_LOOP_SHARE_US))<<"what the refusal skipped stays due";
    EXPECT_EQ(reads,1u)<<"one attempt of a port a round, however much of the pass is left";
    EXPECT_FALSE(loop.retry(loop.retry_ctx,CTRL_LOOP_SHARE_US))<<"a refused attempt waits for its retry";
    EXPECT_EQ(reads,2u)<<"and the next round tries what the refusal skipped";
    EXPECT_FALSE(loop.retry(loop.retry_ctx,CTRL_LOOP_SHARE_US));
    EXPECT_EQ(reads,2u)<<"each once, until its retry";
}

// An AVB interface's GET_AVB_INFO and GET_AS_PATH read through its own window, every other notice through the first
// interface's, so only those two are a port at even and at odd indices (aecp.c, scan).
TEST_F(Mailbox, ARoundTriesAPortOfEachWindow)
{
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){*v={};return false;});
    receive(0);service();
    aecp_changed(&adapter.core,9,0,2u);aecp_changed(&adapter.core,6,0,1u);
    auto &odd=desc(6,0);
    const auto event=static_cast<size_t>(&odd-descriptors.data());
    const auto even=static_cast<size_t>(&desc(9,0)-descriptors.data());
    odd.index=1u;events[event].pending=2u; // this model's odd index, as a second interface's would be
    static_cast<void>(loop.retry(loop.retry_ctx,CTRL_LOOP_SHARE_US));
    odd.index=0u;
    EXPECT_NE(events[event].retry_pending,0u);
    EXPECT_NE(events[even].retry_pending,0u)<<"GET_AVB_INFO's odd index is another window's, each tried beside the other's refusal";
}

TEST_F(Mailbox, ARoundTriesStreamInfoOnceAtEveryIndex)
{
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){*v={};return false;});
    receive(0);service();
    aecp_changed(&adapter.core,5,0,1u);aecp_changed(&adapter.core,6,0,1u);
    auto &odd=desc(6,0);
    const auto event=static_cast<size_t>(&odd-descriptors.data());
    odd.index=1u; // an odd index reads the same window
    static_cast<void>(loop.retry(loop.retry_ctx,CTRL_LOOP_SHARE_US));
    odd.index=0u;
    EXPECT_EQ(events[event].retry_pending,0u)<<"the odd index is the same port, skipped beside the even one's refusal";
}

// A refused attempt costs its round (AECP_ATTEMPT_US, aecp.h): an attempt starts with a notice's time left, and what a
// refusal charges decides whether the next port is tried in that pass.
TEST_F(Mailbox, ARefusedAttemptIsChargedToItsRound)
{
    unsigned avb=0;
    unsigned path=0;
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){++avb;*v={};return false;});
    ON_CALL(mock,Path).WillByDefault([&](unsigned,uint16_t,uint64_t*,size_t,size_t*n){++path;*n=0;return true;});
    receive(0);service();
    aecp_changed(&adapter.core,9,0,6u);
    avb=path=0;
    EXPECT_TRUE(loop.retry(loop.retry_ctx,AECP_ROUND_COLD_US+AECP_NOTICE_US-1u));
    EXPECT_EQ(avb,0u)<<"a round with less than a notice's time left tries nothing";
    EXPECT_TRUE(loop.retry(loop.retry_ctx,AECP_ROUND_COLD_US+AECP_NOTICE_US+AECP_ATTEMPT_US-1u))<<"the notice beside a refused one stays due";
    EXPECT_EQ(avb,1u);
    EXPECT_EQ(path,0u)<<"a refusal charged below a notice's time ends the round";
    const uint32_t before=adapter.core.tx_cookie;
    static_cast<void>(loop.retry(loop.retry_ctx,AECP_ROUND_COLD_US+AECP_NOTICE_US));
    EXPECT_EQ(path,1u)<<"the next round goes on to the next port";
    EXPECT_EQ(adapter.core.tx_cookie-before,1u);
}

TEST_F(Mailbox, ARoundWithRoomPastARefusalGoesOnToTheNextPort)
{
    unsigned path=0;
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){*v={};return false;});
    ON_CALL(mock,Path).WillByDefault([&](unsigned,uint16_t,uint64_t*,size_t,size_t*n){++path;*n=0;return true;});
    receive(0);service();
    aecp_changed(&adapter.core,9,0,6u);
    path=0;
    const uint32_t before=adapter.core.tx_cookie;
    static_cast<void>(loop.retry(loop.retry_ctx,AECP_ROUND_COLD_US+AECP_NOTICE_US+AECP_ATTEMPT_US));
    EXPECT_EQ(path,1u)<<"a notice's time left after the refusal's charge";
    EXPECT_EQ(adapter.core.tx_cookie-before,1u);
}

// A notice with no room goes on owing: a ring that refuses its frame, or a queue that has no room for its completion.
TEST_F(Mailbox, ANoticeWithNoRoomStaysOwed)
{
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){*v={};return true;});
    receive(36);service();
    Bytes filler(60);filler[14]=0xfb;
    mbx_model_tx_pause(&fabric,true);
    while(mbx_tx_send(MBX_CH_AECP,0,filler.data(),filler.size())==MBX_STATUS_OK){}
    aecp_changed(&adapter.core,5,0,1);
    EXPECT_TRUE(loop.retry(loop.retry_ctx,AECP_ROUND_COLD_US+AECP_NOTICE_US))<<"a notice the ring has no room for stays owed";
    EXPECT_TRUE(adapter.core.notify);
    mbx_model_tx_pause(&fabric,false);service(100);
    EXPECT_FALSE(adapter.core.notify)<<"and goes when it has";
    for(unsigned n=0;n<AECP_MBX_COMPLETIONS;++n){
        ASSERT_TRUE(adapter.ports.fan(&adapter,0,filler.data(),filler.size())==AECP_FAN_TAKEN&&
                    adapter.ports.fan_end(&adapter,n,true)==AECP_FAN_TAKEN);
    }
    aecp_changed(&adapter.core,5,0,1);
    EXPECT_TRUE(loop.retry(loop.retry_ctx,AECP_ROUND_COLD_US+AECP_NOTICE_US))<<"a notice with no room for its completion stays owed";
    EXPECT_TRUE(adapter.core.notify);
    service(100);
    EXPECT_FALSE(adapter.core.notify)<<"until the queue has";
}

// #665: through the fan port a notice's frames alternate between the notice and its copy while the mover reads the one
// before, and the ring carries each addressed to its recipient alone (Core.ANoticeIsAddressedToEachRecipientAlone).
TEST_F(Mailbox, ANoticeThroughTheFanPortIsAddressedToEachRecipientAlone)
{
    auto expected=recipients();
    std::vector<Recipient> order{expected[0],{CTLR,CMAC,0,0}};order.insert(order.end(),expected.begin()+1,expected.end());
    for(auto &r:order){
        auto p=command(36,{},r.id,r.interface);put(p,6,r.mac,6);
        ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),r.interface));service();mbx_model_advance_ms(&fabric,5);
    }
    Bytes unlock(16);put(unlock,0,1,4);
    for(const Bytes &body:{Bytes(16),unlock}){
        const uint32_t before=fabric.tx_sent;receive(1,body);service(20);
        std::vector<const mbx_model_tx*> aecp;
        for(uint32_t k=before;k<fabric.tx_sent;++k){
            auto p=mbx_model_tx_frame(&fabric,k);
            if(p!=nullptr&&p->channel==MBX_CH_AECP)aecp.push_back(p);
        }
        ASSERT_EQ(aecp.size(),1u+expected.size())<<"the response, then one notice a recipient";
        for(size_t k=0;k<expected.size();++k){
            const mbx_model_tx *p=aecp[1+k];
            EXPECT_TRUE(p->interface==expected[k].interface&&addressed(Bytes(p->bytes,p->bytes+p->len),expected[k]))
                <<"notice "<<k<<" through the fan port carries its recipient's addresses and sequence";
            ++expected[k].sequence;
        }
        mbx_model_advance_ms(&fabric,5);
    }
}

// The bound on notices queued behind one another (FR_NFR.md 3.4.1, aecp_mbx.h): every notice the model holds pending at
// once, a record before every pass, each pass charged all of THE SHARE, from the port's answer. The first keeps its
// own bound and every other the queue's.
TEST_F(Mailbox, EveryNoticePendingAtOnceMeetsItsBound)
{
    bool answers=false;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){*v={};return answers;});
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){*v={};return answers;});
    ON_CALL(mock,Counters).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_counters*v){*v={};return answers;});
    ON_CALL(mock,Path).WillByDefault([&](unsigned,uint16_t,uint64_t*,size_t,size_t*n){*n=0;return answers;});
    receive(0);service();
    for(const auto &d:descriptors)aecp_changed(&adapter.core,d.type,d.index,15u);
    // the first attempts fail, and each retry backs off to the 8 ms spacing
    for(unsigned k=0;k<16u;++k){mbx_model_advance_ms(&fabric,2);service();}
    const auto pending=[&]{
        unsigned n=0;
        for(const auto &e:events)n+=static_cast<unsigned>(__builtin_popcount(e.pending));
        return n;
    };
    answers=true;
    const uint32_t from=mbx_now_ms();
    EXPECT_GT(pending(),1u)<<"a queue of notices";
    EXPECT_LE(pending(),AECP_NOTICES_MOST)<<"no more than the most a reset leaves";
    auto p=command(36);
    uint32_t first=0;
    uint32_t last=0;
    while(pending()!=0u&&mbx_now_ms()-from<2u*AECP_QUEUED_MS){
        mbx_model_advance_ms(&fabric,CTRL_LOOP_SHARE_US/1000u);
        static_cast<void>(mbx_model_rx(&fabric,p.data(),p.size(),0)); // as its rate admits
        const unsigned before=pending();
        (void)ctrl_loop_service(&loop);
        if(pending()!=before){
            last=mbx_now_ms()-from+CTRL_LOOP_SHARE_US/1000u;
            first=first!=0?first:last;
        }
    }
    EXPECT_EQ(pending(),0u);
    EXPECT_NE(first,0u);
    EXPECT_LE(first,AECP_QUEUED_FIRST_MS)<<"the first queued notice within its own bound";
    EXPECT_LE(last,AECP_QUEUED_MS)<<"every queued notice within AECP_QUEUED_MS";
}

// The most notices a datapath reset can leave pending (aecp.h, AECP_NOTICES_MOST; #894's held-egress
// ruling, item (b)(iv)): every notice the image's descriptors hold is kept at once, at one interface
// exactly the most its shape header's descriptors derive, and each is built and sent once as its port answers.
TEST_F(Mailbox, EveryNoticeTheDescriptorsHoldIsKeptAndSentOnce)
{
    bool answers=false;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){*v={};return answers;});
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){*v={};return answers;});
    ON_CALL(mock,Counters).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_counters*v){*v={};return answers;});
    ON_CALL(mock,Path).WillByDefault([&](unsigned,uint16_t,uint64_t*,size_t,size_t*n){*n=0;return answers;});
    receive(36);
    unsigned held=0;
    for(const auto &d:descriptors){
        held+=d.type==5u||d.type==6u?2u:d.type==9u?3u:d.type==36u?1u:0u;
        aecp_changed(&adapter.core,d.type,d.index,15u);
    }
    const auto pending=[&]{
        unsigned n=0;
        for(const auto &e:events)n+=static_cast<unsigned>(__builtin_popcount(e.pending));
        return n;
    };
    EXPECT_EQ(pending(),held)<<"every notice the descriptors hold is kept at once";
    if(MBX_N_IF==1u){
        EXPECT_EQ(AECP_NOTICES_MOST,held)<<"one interface's most is its descriptors' own";
    }
    EXPECT_LE(held,AECP_NOTICES_MOST)<<"no more than the most a reset leaves";
    std::map<std::array<uint64_t,3>,unsigned> sent;
    uint32_t seen=fabric.tx_sent;
    answers=true;
    for(unsigned k=0;k<2000u&&pending()!=0u;++k){
        mbx_model_advance_ms(&fabric,2);
        service(1);
        for(;seen<fabric.tx_sent;++seen){
            const mbx_model_tx *p=mbx_model_tx_frame(&fabric,seen);
            ASSERT_NE(p,nullptr)<<"every frame read before the capture wraps";
            if(p->channel==MBX_CH_AECP&&p->len>41u&&(get(p->bytes+36,2)&0x8000u)!=0u){
                ++sent[{get(p->bytes+36,2)&0x7fffu,get(p->bytes+38,2),get(p->bytes+40,2)}];
            }
        }
    }
    EXPECT_EQ(pending(),0u)<<"every kept notice is built";
    unsigned once=0;
    for(const auto &[notice,count]:sent)once+=count==1u?1u:0u;
    EXPECT_EQ(sent.size(),held)<<"every notice the descriptors hold is sent, none dropped";
    EXPECT_EQ(once,held)<<"each once";
}

// THE TIERS (#894): beside held tier-1 or THE DRAIN's work, THE RETRY's round is a queue's first notice alone, tier
// 1's, and only the first: once a round sends one, the queue's next is tier 2's until the queue is served to its end.
TEST_F(Mailbox, ARoundBesideHeldWorkIsAQueuesFirstNoticeAlone)
{
    EXPECT_TRUE(loop.retry_first)<<"a queue's first notice is tier 1's from the attach";
    bool answers=false;
    ON_CALL(mock,Stream).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_stream_info*v){*v={};return answers;});
    ON_CALL(mock,Avb).WillByDefault([&](unsigned,uint16_t,aecp_avb_info*v){*v={};return answers;});
    ON_CALL(mock,Counters).WillByDefault([&](unsigned,uint16_t,uint16_t,aecp_counters*v){*v={};return answers;});
    ON_CALL(mock,Path).WillByDefault([&](unsigned,uint16_t,uint64_t*,size_t,size_t*n){*n=0;return answers;});
    receive(0);service();
    for(const auto &d:descriptors)aecp_changed(&adapter.core,d.type,d.index,15u);
    for(unsigned k=0;k<16u;++k){mbx_model_advance_ms(&fabric,2);service();}
    const auto pending=[&]{
        unsigned n=0;
        for(const auto &e:events)n+=static_cast<unsigned>(__builtin_popcount(e.pending));
        return n;
    };
    answers=true;
    mbx_model_advance_ms(&fabric,AECP_RETRY_MAX_MS);
    const unsigned before=pending();
    ASSERT_GT(before,2u)<<"(a queue of notices)";
    loop.round_one=true;loop.retry_first=true;
    (void)loop.retry(loop.retry_ctx,CTRL_LOOP_SLICE_US-CTRL_LOOP_SHARE_MARGIN_US);
    EXPECT_EQ(pending(),before-1u)<<"a round beside held work builds a queue's first notice alone";
    EXPECT_FALSE(loop.retry_first)<<"and the queue's next is no longer its first";
    loop.round_one=false;
    (void)loop.retry(loop.retry_ctx,CTRL_LOOP_SLICE_US-CTRL_LOOP_SHARE_MARGIN_US);
    EXPECT_GT(before-1u-pending(),1u)<<"a round beside nothing builds what its slice holds";
    for(unsigned k=0;k<64u&&pending()!=0u;++k){mbx_model_advance_ms(&fabric,2);service();}
    EXPECT_EQ(pending(),0u);
    EXPECT_TRUE(loop.retry_first)<<"a queue served to its end leaves its next notice a queue's first";
}

// THE PACE (#904, #894; aecp_mbx.h): an ADD or REMOVE_AUDIO_MAPPINGS that is checked holds the AECP channel's next
// record in its ring, never dropped, until AECP_PACE_MS after the edit was taken, by the core's clock, which each pass's
// poll moves on; the held record is then taken and answered, and a held edit paces the next from its own take. Before
// any edit nothing is held, and neither a command that is no edit nor an edit refused before its checks holds anything.
TEST_F(Mailbox, AnEditHoldsTheNextRecordForThePaceAndDropsNone)
{
    auto send=[&](unsigned cmd,const Bytes &body){auto p=command(cmd,body);
        ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));service();};
    const Bytes query=target(14,0,8);
    Bytes edit=target(14,0,16);put(edit,4,1,2);put(edit,10,1,2);put(edit,12,1,2);
    uint32_t sent=fabric.tx_sent;send(43,query);
    EXPECT_EQ(fabric.tx_sent,sent+1)<<"before any edit nothing is held";
    sent=fabric.tx_sent;send(43,query);EXPECT_EQ(fabric.tx_sent,sent+1)<<"a command that is no edit holds nothing";
    adapter.core.locked=true;adapter.core.lock_owner=CTLR+1;
    send(44,edit);sent=fabric.tx_sent;send(43,query);
    EXPECT_EQ(fabric.tx_sent,sent+1)<<"an edit refused before its checks holds nothing";
    adapter.core.locked=false;
    sent=fabric.tx_sent;send(44,edit);ASSERT_EQ(fabric.tx_sent,sent+1)<<"(an edit is taken while no pace holds)";
    for(unsigned edits=0;edits<2;++edits){
        sent=fabric.tx_sent;send(edits?43:45,edits?query:edit);
        for(unsigned ms=1;ms<AECP_PACE_MS;++ms){
            mbx_model_advance_ms(&fabric,1);service();
            ASSERT_EQ(fabric.tx_sent,sent)<<"held "<<ms<<" ms after the edit, to the pace's last millisecond";
        }
        mbx_model_advance_ms(&fabric,1);service();
        ASSERT_EQ(fabric.tx_sent,sent+1)<<"the held record is taken and answered once the pace has passed, never dropped";
        EXPECT_EQ(get(mbx_model_tx_frame(&fabric,sent)->bytes+36,2)&0x7fffu,edits?0x2bu:0x2du)<<"the held record's answer";
    }
}

// THE PACE (#894; aecp_mbx.h): an accepted SET_CONFIGURATION costs a paced record's, so it holds the AECP channel's
// next record as a checked edit does, until AECP_PACE_MS after it was taken, never dropped; one refused, its stream
// running, holds nothing.
TEST_F(Mailbox, AnAcceptedConfigurationHoldsTheNextRecordForThePace)
{
    auto send=[&](unsigned cmd,const Bytes &body){auto p=command(cmd,body);
        ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));service();};
    const Bytes query=target(14,0,8);
    const Bytes config(4);
    streaming=true;uint32_t sent=fabric.tx_sent;send(6,config);ASSERT_EQ(fabric.tx_sent,sent+1);
    EXPECT_EQ(get(mbx_model_tx_frame(&fabric,sent)->bytes+16,2)>>11,12u)<<"(refused, its stream running)";
    sent=fabric.tx_sent;send(43,query);EXPECT_EQ(fabric.tx_sent,sent+1)<<"a refused SET_CONFIGURATION holds nothing";
    streaming=false;sent=fabric.tx_sent;send(6,config);ASSERT_EQ(fabric.tx_sent,sent+1)<<"(accepted while no pace holds)";
    EXPECT_EQ(get(mbx_model_tx_frame(&fabric,sent)->bytes+16,2)>>11,0u);
    sent=fabric.tx_sent;send(43,query);
    for(unsigned ms=1;ms<AECP_PACE_MS;++ms){
        mbx_model_advance_ms(&fabric,1);service();
        ASSERT_EQ(fabric.tx_sent,sent)<<"held "<<ms<<" ms after the accepted SET_CONFIGURATION";
    }
    mbx_model_advance_ms(&fabric,1);service();
    ASSERT_EQ(fabric.tx_sent,sent+1)<<"the held record is taken and answered once the pace has passed, never dropped";
    EXPECT_EQ(get(mbx_model_tx_frame(&fabric,sent)->bytes+36,2)&0x7fffu,0x2bu)<<"the held record's answer";
}

TEST_F(Mailbox, FullTransmitRingAndCompletionQueueKeepTheirOwedResponse)
{
    mbx_model_tx_pause(&fabric,true);Bytes filler(60);filler[14]=0xfb;
    while(mbx_tx_send(MBX_CH_AECP,0,filler.data(),filler.size())==MBX_STATUS_OK){}
    receive(2);EXPECT_TRUE(adapter.core.response_owed);auto before=fabric.tx_sent;
    mbx_model_tx_pause(&fabric,false);service(100);
    EXPECT_FALSE(adapter.core.response_owed);EXPECT_GT(fabric.tx_sent,before);
    const auto notice=[&](uint32_t cookie){
        return adapter.ports.fan(&adapter,0,filler.data(),filler.size())==AECP_FAN_TAKEN&&
               adapter.ports.fan_end(&adapter,cookie,true)==AECP_FAN_TAKEN;
    };
    for(unsigned n=0;n<5;++n)ASSERT_TRUE(notice(200+n));
    service(100);ASSERT_EQ(adapter.completion_count,0u);
    const unsigned head=adapter.completion_head;
    ASSERT_NE(head,0u)<<"the head has moved, so the full queue below wraps";
    for(unsigned n=0;n<AECP_MBX_COMPLETIONS;++n)
        ASSERT_TRUE(notice(n));
    EXPECT_FALSE(notice(100));
    EXPECT_EQ(adapter.completion_count,AECP_MBX_COMPLETIONS);
    for(unsigned k=0;k<AECP_MBX_COMPLETIONS;++k)
        EXPECT_EQ(adapter.completions[(head+k)%AECP_MBX_COMPLETIONS].cookie,k)
            <<"a full queue holds every completion in its order across the wrap";
    service(100);
    EXPECT_EQ(adapter.completion_count,0u);
    mbx_event e{};e.type=MBX_EV_TYPE_TIMER;e.timer_slot=6;e.timer_tag=adapter.tag;
    adapter.armed=false;loop.sinks[0].fn(loop.sinks[0].ctx,&e);EXPECT_EQ(adapter.stale_expiries,1u);
}

namespace {
struct Latency : Mailbox {
    uint64_t ns=0;
    uint64_t accesses=0;
    std::vector<uint64_t> commits;
    static void trace(void *p,bool write,uint32_t offset,uint32_t) {
        auto &s=*static_cast<Latency*>(p);s.ns+=100;++s.accesses;
        if(write&&offset==MBX_CH_BASE+MBX_CH_AECP*MBX_CH_STRIDE+MBX_CH_REG_TX_HEAD)s.commits.push_back(s.ns);
    }
    void SetUp() override {Mailbox::SetUp();mbx_host_trace(trace,this);}
    void TearDown() override {mbx_host_trace(nullptr,nullptr);Mailbox::TearDown();}
    void check(unsigned path,uint64_t origin,uint64_t end) {
        uint64_t elapsed=end-origin+1000100; // same F0-F4 desk CPU/observation allowance
        std::printf("H-AECP if=%u path=%u elapsed_ns=%llu accesses=%llu\n",MBX_N_IF,path,
                    (unsigned long long)elapsed,(unsigned long long)accesses);
        EXPECT_LE(elapsed,aecp_service_limit_ns)<<"original event service budget";
        EXPECT_LE(elapsed,aecp_response_limit_ns)<<"IEEE 1722.1 9.3.2.6 / Milan 5.4.3.4 response deadline";
    }
};
}

TEST_F(Latency, EveryCommandAndRefusalUsesOneArrivalBudget)
{
    ON_CALL(mock,Path).WillByDefault([](unsigned,uint16_t,uint64_t*v,size_t capacity,size_t*n){
        *n=capacity;for(size_t k=0;k<capacity;++k)v[k]=k;return true;
    });
    for(unsigned i=0;i<MBX_N_IF;++i){
        for(const auto &d:descriptors){
            auto b=Bytes(8);put(b,4,d.type,2);put(b,6,d.index,2);
            auto origin=ns;auto count=commits.size();receive(4,b,CTLR,i);
            ASSERT_GT(commits.size(),count);check(4,origin,commits.back());mbx_model_advance_ms(&fabric,5);
        }
        std::vector<std::pair<unsigned,Bytes>> cases={{0,Bytes(16)},{1,Bytes(16)},{2,{}},{6,Bytes(4)},
            {7,{}},{8,target(5,0,12)},{9,target(5,0)},{14,target(6,0,84)},{15,target(6,0)},
            {16,target(0,0,72)},{17,target(0,0,8)},{20,target(2,0,8)},{21,target(2,0)},
            {22,target(36,0,8)},{23,target(36,0)},{24,target(26,0,5)},{25,target(26,0)},
            {34,target(5,0)},{35,target(5,0)},{36,{}},{37,{}},{38,target(26,0)},{39,target(9,0)},
            {40,Bytes(4)},{41,target(5,0)},{43,target(14,0,8)},{44,target(14,0,1416)},
            {45,target(14,0,1416)},{75,Bytes(52)},{0x3fff,Bytes(1476)}};
        for(auto &[cmd,b]:cases){
            if(cmd==8)put(b,4,get(desc(5).defaults+74,8),8);
            if(cmd==14)put(b,4,0x20000000,4);
            if(cmd==20)put(b,4,48000,4);
            if(cmd==44||cmd==45)put(b,4,176,2); // Maximum row count, identical legal mappings.
            if(cmd==75){
                for(unsigned n=0;n<3;++n){put(b,12*n,4,2);put(b,12*n+6,41,2);put(b,12*n+8,5,2);}
                put(b,36,8,2);put(b,42,17,2); // Three counter blocks plus a name fill 512 response bytes.
            }
            for(bool malformed:{false,true}){
                auto origin=ns,count=commits.size();
                auto body=malformed?Bytes(3):b;
                receive(cmd,body,CTLR,i);
                if(adapter.core.start_pending){aecp_start_done(&adapter.core,true,false);service();}
                ASSERT_GT(commits.size(),count)<<cmd;check(cmd,origin,commits.back());
                if(!malformed&&(cmd==40||cmd==44||cmd==45||cmd==75)){
                    auto emitted=mbx_model_tx_frame(&fabric,fabric.tx_sent-1);ASSERT_NE(emitted,nullptr);
                    EXPECT_EQ(get(emitted->bytes+16,2)>>11,0u)<<"maximum path is a successful response";
                    unsigned expected=cmd==40?554u:cmd==75?550u:1454u;
                    EXPECT_EQ(emitted->len,expected)<<"maximum path retains its full response body";
                }
                // an edit's next record, and an accepted SET_CONFIGURATION's, waits for THE PACE (aecp_mbx.h), so
                // the next arrives a pace on
                mbx_model_advance_ms(&fabric,!malformed&&(cmd==44||cmd==45||cmd==6)?AECP_PACE_MS:5);
            }
        }
        for(unsigned msg:{2u,4u,8u}){
            auto p=command(0,Bytes(8),CTLR,i,msg);auto origin=ns,count=commits.size();
            ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),i));service();
            ASSERT_GT(commits.size(),count);check(512+msg,origin,commits.back());
            if(msg==8){EXPECT_LE(commits.back()-origin+1000100,15000000u)
                <<"IEEE 9.7.2.7 HDCP response deadline";}
            mbx_model_advance_ms(&fabric,5);
        }
        for(unsigned cmd:{0u,1u,2u}){
            Bytes b={0xc5,0x0a,0xc1,0,0,0,0,0};put(b,4,cmd,2);b.resize(16);b.back()=1;
            auto p=command(0x001b,b,CTLR,i,6);auto origin=ns,count=commits.size();
            ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),i));service();
            ASSERT_GT(commits.size(),count);check(256+cmd,origin,commits.back());mbx_model_advance_ms(&fabric,5);
        }
    }
}

TEST_F(Latency, NotificationFanoutAndStallsRetainTheirOriginalOrigin)
{
    for(unsigned i=0;i<MBX_N_IF;++i)for(unsigned n=0;n<16;++n){
        receive(36,{},CTLR+n,i);mbx_model_advance_ms(&fabric,5);
    }
    for(auto [type,bits]:std::vector<std::array<unsigned,2>>{{5,1},{6,1},{9,2},{9,4},{5,8},{6,8},{9,8},{36,8}}){
        auto origin=ns,count=commits.size();aecp_changed(&adapter.core,type,0,bits);service(100);
        ASSERT_EQ(commits.size()-count,16u*MBX_N_IF);check(0x8000+type,origin,commits.back());
    }
    for(unsigned stall:{1u,11u}){
        mbx_model_tx_pause(&fabric,true);Bytes filler(60);filler[14]=0xfb;
        while(mbx_tx_send(MBX_CH_AECP,0,filler.data(),filler.size())==MBX_STATUS_OK){}
        commits.clear();const uint64_t origin=ns;receive(2);
        EXPECT_TRUE(commits.empty());mbx_model_advance_ms(&fabric,stall);ns+=uint64_t(stall)*1000000;
        mbx_model_tx_pause(&fabric,false);service(100);ASSERT_FALSE(commits.empty());
        if(stall==1)check(2,origin,commits.front());
        else EXPECT_GT(commits.front()-origin+1000100,aecp_service_limit_ns)<<"late output cannot restart the service clock";
    }
}

TEST_F(Latency, DeferredFailureAndTimerPathsUseTheirDueTime)
{
    auto origin=ns,count=commits.size();receive(34,target(5,0));
    ASSERT_TRUE(commits.empty());
    mbx_model_advance_ms(&fabric,8);ns+=8000000;service();
    ASSERT_GT(commits.size(),count);check(34,origin,commits.back());
    EXPECT_EQ(get(mbx_model_tx_frame(&fabric,0)->bytes+16,2)>>11,10u);
    for(unsigned i=0;i<MBX_N_IF;++i)receive(36,{},CTLR+i,i);
    for(unsigned delay:{42345u,250u,250u}){
        mbx_model_advance_ms(&fabric,delay);origin=ns;count=commits.size();service(100);
        ASSERT_EQ(commits.size()-count,MBX_N_IF);check(3,origin,commits.back());
    }
    receive(36);receive(1,Bytes(16));
    mbx_model_advance_ms(&fabric,60000);origin=ns;count=commits.size();service(100);
    ASSERT_GT(commits.size(),count);check(1,origin,commits.back());
    EXPECT_FALSE(adapter.core.locked);
}

// ---- contract 2.3: the AECP owner's face block (#665). The datapath behind it
// is Far: it answers each window's request from its own words and takes each
// commit, recording the block it took, so a check reads what the datapath
// would hold. ----
namespace {
struct Far {
    mbx_model_reply reply=MBX_MODEL_ANSWER;
    bool ack=true;
    unsigned deaf=0;                  // interfaces whose acknowledgement does not return, one bit each
    uint64_t verdict=3;
    const uint64_t *clock=nullptr;
    std::vector<std::pair<unsigned,std::vector<uint32_t>>> commits;   // interface, the block it took
    std::vector<uint64_t> taken_at;                                   // the trace clock at each
    unsigned requests[MBX_WINDOWS]{};
    std::array<std::vector<uint64_t>,MBX_N_IF> asp{};   // the path sequence each interface's datapath serves
    uint64_t asp_count=~0ull;                           // a count word other than the sequence's length, when set
    std::vector<std::array<uint32_t,3>> asked;          // each GSI kind 2 request: interface, GSI_REQ, GSI_SEL
    std::vector<unsigned> selectors;                                  // each GSI request's selector
    //! The datapath's map store behind the EDIT window (#923), as milan_datapath.sv's transaction server keeps it:
    //! each dynamic port's live mappings, a transaction's records claimed as they validate and written as each
    //! commits. mute decides a beat: 0 the store's own verdict, 1 refused, 2 no answer in the window's bound. A
    //! begin, a record's validation or the commit-begin with no answer is held, not taken. A record's commit or the
    //! finish is taken and only its reply is lost: the release's engine reserves the transaction at an accepted
    //! commit-begin and has those beats complete without back-pressure (KL_aecp_engine.sv, the transaction face), so
    //! the store never skips a write after it.
    struct Beat { unsigned phase,rec,count,type,index; bool remove; aecp_mapping r; };
    std::vector<Beat> beats;                                                // every beat the store took, in order
    std::map<std::pair<unsigned,unsigned>,std::vector<aecp_mapping>> live;  // port (type, index): its mappings
    std::vector<std::pair<unsigned,unsigned>> dynamic{{14,0},{15,0}};
    std::vector<aecp_mapping> claims;
    bool open=false;   // a transaction begun on a dynamic port
    bool moved=false;  // and a mapping changed
    std::function<unsigned(const Beat &)> mute;
    static bool keyed(bool input,const aecp_mapping &x,const aecp_mapping &y) {
        return input?x.cluster==y.cluster&&x.cluster_channel==y.cluster_channel:x.stream==y.stream&&x.channel==y.channel;
    }
    bool valid(const Beat &b) {
        bool input=b.type==14;auto &rows=live[{b.type,b.index}];
        for(auto &c:claims)if(keyed(input,c,b.r)&&!(c==b.r))return false;
        bool held=std::find(rows.begin(),rows.end(),b.r)!=rows.end();
        if(b.remove)return held||std::find(claims.begin(),claims.end(),b.r)!=claims.end();
        for(auto &[port,others]:live){
            if(port.first!=b.type||(port.second!=b.index&&input))continue;
            for(auto &o:others)if(keyed(input,o,b.r)&&!(o==b.r&&port.second==b.index))return false;
        }
        return true;
    }
    uint64_t edit(const uint32_t *r,mbx_model_reply *reply) {
        Beat b{r[1]&7u,(r[1]>>8)&255u,r[1]>>16,r[0]&0xffffu,r[0]>>16,((r[1]>>4)&1u)!=0,
               {uint16_t(r[3]>>16),uint16_t(r[3]),uint16_t(r[2]>>16),uint16_t(r[2])}};
        unsigned verdict=mute?mute(b):0u;
        bool reserved=b.phase==5u||b.phase==2u;
        if(verdict==2u&&!reserved){*reply=MBX_MODEL_SILENT;return 0;}
        if(verdict==2u){*reply=MBX_MODEL_SILENT;verdict=0u;}   // taken; its reply lost
        beats.push_back(b);
        auto &rows=live[{b.type,b.index}];
        bool ok=verdict==0u;
        switch(b.phase){
        case 0:
            open=std::find(dynamic.begin(),dynamic.end(),std::make_pair(b.type,b.index))!=dynamic.end();
            claims.clear();moved=false;return ok&&open;
        case 4:
            ok=ok&&open&&b.rec<b.count&&valid(b);
            if(ok)claims.push_back(b.r);
            return ok;
        case 1: return ok&&open;
        case 5: {
            auto at=std::find(rows.begin(),rows.end(),b.r);
            if(b.remove&&at!=rows.end()){rows.erase(at);moved=true;}
            if(!b.remove&&at==rows.end()){rows.push_back(b.r);moved=true;}
            return 1;
        }
        case 2: open=false;return moved;
        default: open=false;claims.clear();return 1;
        }
    }
    static mbx_model_reply answer(void *p,unsigned i,unsigned w,const uint32_t *r,uint64_t *d) {
        auto &f=*static_cast<Far*>(p);++f.requests[w];
        if(w==MBX_WIN_GSI)f.selectors.push_back((r[1]>>4)&15u);
        if(w==MBX_WIN_GSI&&(r[1]&3u)==2u){f.asked.push_back({i,r[0],r[1]});*d=f.path(i,r[1]);return f.reply;}
        *d=word(i,w,r,f.verdict);
        mbx_model_reply reply=f.reply;
        if(w==MBX_WIN_EDIT)*d=f.edit(r,&reply);
        return reply;
    }
    //! GET_AS_PATH's words (kind 2), the processor face's layout: selector 0 the count, 8 the entry at the ordinal.
    uint64_t path(unsigned i,uint32_t sel) const {
        const unsigned word_sel=(sel>>4)&15u;
        const unsigned ord=(sel>>8)&255u;
        if(word_sel==0u)return asp_count!=~0ull?asp_count:asp.at(i).size();
        return word_sel==8u&&ord<asp.at(i).size()?asp.at(i)[ord]:0u;
    }
    static bool commit(void *p,unsigned i,const uint32_t *b) {
        auto &f=*static_cast<Far*>(p);f.commits.emplace_back(i,std::vector<uint32_t>(b,b+MBX_FACE_STRIDE/4));
        f.taken_at.push_back(f.clock?*f.clock:0);return f.ack&&((f.deaf>>i)&1u)==0;
    }
    //! The datapath's answer words: a counter quadlet names its descriptor and word,
    //! the GET_STREAM_INFO and GET_AVB_INFO words are the processor face's layout.
    static uint64_t word(unsigned i,unsigned w,const uint32_t *r,uint64_t verdict) {
        unsigned type=r[0]&0xffffu,index=r[0]>>16;
        if(w==MBX_WIN_CTR){unsigned q=r[1]&63u;return q==32u?0xf3fu:(0x80000000u|(i<<24)|(type<<16)|(index<<8)|q);}
        unsigned kind=r[1]&3u,sel=(r[1]>>4)&15u;
        if(w==MBX_WIN_GSI&&kind==0){
            switch(sel){
            case 0:return type==5?0x80000000u:0xf2000000u;
            case 2:return 0x0102030405060708ull;
            case 3:return 12345;
            case 4:return (0x91e0f0000101ull<<16)|(0x22u<<8);
            case 5:return 0x8877665544332211ull;
            case 6:return (uint64_t(2)<<48)|7u;
            case 15:return verdict;
            default:return 0;
            }
        }
        if(w==MBX_WIN_GSI&&kind==1){
            if(sel==0)return 0x0123456789abcdefull;
            if(sel==1)return (uint64_t(123456)<<32)|(uint64_t(9)<<24)|(uint64_t(0x7a)<<16)|1u;
            if(sel==8)return 0x06030002u;
        }
        return 0;
    }
};
uint32_t at(const std::vector<uint32_t> &block,uint32_t reg,uint32_t lsb,uint32_t width) {
    uint32_t mask=width>=32?0xffffffffu:((1u<<width)-1u);return (block.at(reg/4)>>lsb)&mask;
}
uint64_t at64(const std::vector<uint32_t> &block,uint32_t lo,uint32_t hi) {
    return (uint64_t(block.at(hi/4))<<32)|block.at(lo/4);
}
constexpr uint32_t SNK=MBX_FACE_SINK_BASE;
constexpr uint32_t SRC=MBX_FACE_SOURCE_BASE;

struct Face : Core {
    mbx_model fabric{};
    Far far{};
    mbx_model_far side{&far,Far::answer,Far::commit};
    aecp_face face{};
    aecp_mbx adapter{};
    ctrl_loop loop{};
    uint64_t ns=0;
    uint64_t accesses=0;
    std::vector<uint64_t> heads;     // the trace clock at each AECP TX_HEAD write
    std::vector<uint64_t> commits;   // and at each F_COMMIT write
    unsigned entries=0;              // writes to a stream's entry, a sink's or a source's
    unsigned edit_req_writes=0,edit_value_writes=0;   // interface 0's EDIT_REQ and EDIT_VALUE (#923)
    static void trace(void *p,bool write,uint32_t offset,uint32_t) {
        auto &s=*static_cast<Face*>(p);s.ns+=100;++s.accesses;
        s.edit_req_writes+=write&&offset==MBX_FACE_BASE+MBX_FACE_REG_EDIT_REQ;
        s.edit_value_writes+=write&&(offset==MBX_FACE_BASE+MBX_FACE_REG_EDIT_VALUE_LO||
                                     offset==MBX_FACE_BASE+MBX_FACE_REG_EDIT_VALUE_HI);
        uint32_t reg=(offset-MBX_FACE_BASE)%MBX_FACE_STRIDE;
        if(write&&offset>=MBX_FACE_BASE&&offset<MBX_FACE_BASE+MBX_N_IF*MBX_FACE_STRIDE&&
           ((reg>=SRC&&reg<SRC+MBX_N_PUB_SOURCES*MBX_FACE_SOURCE_STRIDE)||
            (reg>=SNK&&reg<SNK+MBX_N_PUB_SINKS*MBX_FACE_SINK_STRIDE)))++s.entries;
        if(write&&offset==MBX_CH_BASE+MBX_CH_AECP*MBX_CH_STRIDE+MBX_CH_REG_TX_HEAD)s.heads.push_back(s.ns);
        if(write&&offset>=MBX_FACE_BASE&&(offset-MBX_FACE_BASE)%MBX_FACE_STRIDE==MBX_FACE_REG_F_COMMIT)
            s.commits.push_back(s.ns);
    }
    void SetUp() override {
        Core::SetUp();mbx_model_reset(&fabric);mbx_model_bind(&fabric,nullptr,nullptr);
        far.clock=&ns;mbx_model_far_bind(&fabric,&side);
        ctrl_loop_init(&loop);aecp_face_init(&face,&ports);
        ASSERT_TRUE(aecp_mbx_init(&adapter,&cfg,&face.ports,6));aecp_face_attach(&face,&adapter.core);
        ASSERT_TRUE(aecp_mbx_attach(&adapter,&loop));
        uint64_t mac[MBX_N_IF];for(unsigned i=0;i<MBX_N_IF;++i)mac[i]=MAC+i;
        ASSERT_TRUE(ctrl_loop_open(&loop,ENTITY,mac));
        mbx_host_trace(trace,this);ASSERT_TRUE(aecp_face_open(&face));aecp_mbx_open(&adapter);
    }
    void TearDown() override {mbx_host_trace(nullptr,nullptr);mbx_model_far_bind(&fabric,nullptr);Core::TearDown();}
    void service(unsigned count=10){for(unsigned n=0;n<count;++n){(void)ctrl_loop_service(&loop);(void)aecp_face_poll(&face);}}
    //! One command and its response (its first frame), its status checked.
    Bytes receive(unsigned cmd,Bytes body={},unsigned status=0,uint64_t id=CTLR,unsigned interface=0) {
        auto p=command(cmd,body,id,interface);uint32_t before=fabric.tx_sent;
        EXPECT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),interface));service();
        if(fabric.tx_sent==before){ADD_FAILURE()<<"command "<<cmd<<" has a response";return Bytes(200);}
        auto f=mbx_model_tx_frame(&fabric,before);Bytes out(f->bytes,f->bytes+f->len);
        EXPECT_EQ(get(out,16,2)>>11,status)<<"status for command "<<cmd;
        // an accepted SET_CONFIGURATION's next record, and a checked edit's, waits for THE PACE (aecp_mbx.h), so the
        // next arrives a pace on
        mbx_model_advance_ms(&fabric,(cmd==6&&status==0)||cmd==44||cmd==45?AECP_PACE_MS:5);
        return out;
    }
    //! An ADD or REMOVE_AUDIO_MAPPINGS body of `rows` at port 0 of `type`.
    static Bytes mappings(unsigned type,const std::vector<aecp_mapping> &rows) {
        Bytes b=target(type,0,8+8*rows.size());put(b,4,rows.size(),2);
        for(size_t k=0;k<rows.size();++k){
            put(b,8+8*k,rows[k].stream,2);put(b,10+8*k,rows[k].channel,2);
            put(b,12+8*k,rows[k].cluster,2);put(b,14+8*k,rows[k].cluster_channel,2);
        }
        return b;
    }
    //! Each answered EDIT beat's phase, and its record's ordinal.
    std::vector<unsigned> phases() { std::vector<unsigned> v;for(auto &b:far.beats)v.push_back(b.phase);return v; }
    std::vector<unsigned> ordinals() { std::vector<unsigned> v;for(auto &b:far.beats)v.push_back(b.rec);return v; }
    //! GET_AUDIO_MAP's first page of port 0 of `type` and the store's mappings of it hold the same mappings (#923).
    void agree(unsigned type) {
        auto out=receive(43,target(type,0,8));
        std::vector<aecp_mapping> got,want=far.live[std::make_pair(type,0u)];
        for(size_t k=0;k<get(out,46,2);++k){
            const uint8_t *r=out.data()+50+8*k;
            got.push_back({uint16_t(get(r,2)),uint16_t(get(r+2,2)),uint16_t(get(r+4,2)),uint16_t(get(r+6,2))});
        }
        auto order=[](const aecp_mapping &x,const aecp_mapping &y){
            return std::tie(x.stream,x.channel,x.cluster,x.cluster_channel)<std::tie(y.stream,y.channel,y.cluster,y.cluster_channel);};
        std::sort(got.begin(),got.end(),order);std::sort(want.begin(),want.end(),order);
        EXPECT_EQ(got,want)<<"GET_AUDIO_MAP and the datapath's store hold the same mappings";
    }
    //! The block interface i's datapath took at its last commit.
    const std::vector<uint32_t> &taken(unsigned i) {
        for(auto it=far.commits.rbegin();it!=far.commits.rend();++it)if(it->first==i)return it->second;
        static const std::vector<uint32_t> none(MBX_FACE_STRIDE/4,0xdeadbeefu);ADD_FAILURE()<<"no commit on "<<i;
        return none;
    }
    unsigned home(unsigned type,unsigned index) { return (unsigned)get(desc(type,index).value+126,2); }
};
}

TEST_F(Face, OpenPublishesEverySettingWithReadyBeforeAecpOpens)
{
    ASSERT_EQ(far.commits.size(),MBX_N_IF)<<"one commit per interface at open";
    EXPECT_EQ(face.commits,MBX_N_IF);EXPECT_EQ(face.late,0u);EXPECT_EQ(fabric.bus_err,0u);
    for(unsigned i=0;i<MBX_N_IF;++i){
        const auto &b=taken(i);
        EXPECT_EQ(at(b,MBX_FACE_REG_F_CTRL,MBX_F_CTRL_READY_LSB,1),1u)<<"F_CTRL.READY published with the settings";
        EXPECT_EQ(at(b,MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_CUR_CONFIG_LSB,16),adapter.core.configuration);
        EXPECT_EQ(at(b,MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),adapter.core.identify);
        EXPECT_EQ(at(b,MBX_FACE_REG_F_CLOCK,MBX_F_CLOCK_SOURCE_INDEX_LSB,16),get(desc(36).value+70,2));
        EXPECT_EQ(at(b,MBX_FACE_REG_F_AECP,MBX_F_AECP_LOCK_HELD_LSB,1),0u);
    }
    for(const auto &d:descriptors){
        if((d.type!=5&&d.type!=6)||d.configuration!=adapter.core.configuration)continue;
        const auto &b=taken(home(d.type,d.index));uint64_t format=get(d.value+74,8);
        if(d.type==5){
            EXPECT_EQ(at64(b,SNK+16*d.index+MBX_FACE_SNK_REG_F_FMT_IN_LO,SNK+16*d.index+MBX_FACE_SNK_REG_F_FMT_IN_HI),format)
                <<"sink "<<d.index<<"'s format on its own interface";
            EXPECT_EQ(at(b,SNK+16*d.index+MBX_FACE_SNK_REG_F_SNK_VALID,MBX_F_SNK_VALID_FMT_IN_LSB,1),0u);
        }else{
            EXPECT_EQ(at64(b,SRC+16*d.index+MBX_FACE_SRC_REG_F_FMT_OUT_LO,SRC+16*d.index+MBX_FACE_SRC_REG_F_FMT_OUT_HI),format);
            EXPECT_EQ(at(b,SRC+16*d.index+MBX_FACE_SRC_REG_F_PT_OFFSET,0,32),adapter.core.cfg.latency[d.index]);
            EXPECT_EQ(at(b,SRC+16*d.index+MBX_FACE_SRC_REG_F_SRC_VALID,0,2),0u);
        }
    }
}

// Each setting is written and its commit taken before the response that
// promises it (docs/ARCHITECTURE_HW_SW_SPLIT.md section 1; Milan v1.2 5.4.5.2;
// IEEE 1722.1-2021 7.5.2), and the block the datapath took holds it.
TEST_F(Face, EachSettingIsCommittedBeforeTheResponseThatPromisesIt)
{
    auto before=[&](const char *what){
        ASSERT_FALSE(commits.empty())<<what<<": a commit";ASSERT_FALSE(heads.empty())<<what<<": a response";
        EXPECT_LT(commits.back(),heads.back())<<what<<": committed before the response";
        EXPECT_LT(far.taken_at.back(),heads.back())<<what<<": taken by the datapath before the response";
        EXPECT_EQ(face.late,0u)<<what;
        EXPECT_EQ(heads.size(),1u)<<what<<": one response, its commit taken inside the port";
    };
    for(unsigned type:{5u,6u}){
        Bytes b=target(type,0,12);uint64_t format=get(desc(type).defaults+74,8);put(b,4,format,8);
        commits.clear();heads.clear();receive(8,b);before("SET_STREAM_FORMAT");
        const auto &blk=taken(home(type,0));
        if(type==5){
            EXPECT_EQ(at64(blk,SNK+MBX_FACE_SNK_REG_F_FMT_IN_LO,SNK+MBX_FACE_SNK_REG_F_FMT_IN_HI),format);
            EXPECT_EQ(at(blk,SNK+MBX_FACE_SNK_REG_F_SNK_VALID,MBX_F_SNK_VALID_FMT_IN_LSB,1),1u)<<"the sink's format is set";
        }else{
            EXPECT_EQ(at64(blk,SRC+MBX_FACE_SRC_REG_F_FMT_OUT_LO,SRC+MBX_FACE_SRC_REG_F_FMT_OUT_HI),format);
            EXPECT_EQ(at(blk,SRC+MBX_FACE_SRC_REG_F_SRC_VALID,MBX_F_SRC_VALID_FMT_OUT_LSB,1),1u)<<"the source's format is set";
        }
        EXPECT_EQ(at(blk,MBX_FACE_REG_F_AECP,MBX_F_AECP_DYN_DIRTY_LSB,1),1u)<<"a persisted setting moved";
    }
    Bytes info=target(6,0,84);put(info,4,0x20000000,4);put(info,24,4321,4);
    commits.clear();heads.clear();receive(14,info);before("SET_STREAM_INFO");
    EXPECT_EQ(at(taken(home(6,0)),SRC+MBX_FACE_SRC_REG_F_PT_OFFSET,0,32),4321u);
    EXPECT_EQ(at(taken(home(6,0)),SRC+MBX_FACE_SRC_REG_F_SRC_VALID,MBX_F_SRC_VALID_PT_OFFSET_LSB,1),1u);
    Bytes clock=target(36,0,8);put(clock,4,get(desc(36).value+70,2),2);
    commits.clear();heads.clear();receive(22,clock);before("SET_CLOCK_SOURCE");
    Bytes identify=target(26,0,5);identify[4]=255;
    commits.clear();heads.clear();receive(24,identify);before("SET_CONTROL IDENTIFY");
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),255u)<<"IDENTIFY in its own field";
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_CUR_CONFIG_LSB,16),adapter.core.configuration)
            <<"CUR_CONFIG in its own field";
    }
    Bytes config(4);put(config,2,0,2);
    commits.clear();heads.clear();receive(6,config);before("SET_CONFIGURATION");
    commits.clear();heads.clear();receive(1,Bytes(16));before("LOCK_ENTITY");
    for(unsigned i=0;i<MBX_N_IF;++i)EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_AECP,MBX_F_AECP_LOCK_HELD_LSB,1),1u);
    Bytes unlock(16);put(unlock,0,1,4);
    commits.clear();heads.clear();receive(1,unlock);before("LOCK_ENTITY release");
    for(unsigned i=0;i<MBX_N_IF;++i)EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_AECP,MBX_F_AECP_LOCK_HELD_LSB,1),0u);
    auto count=far.commits.size();receive(1,unlock);
    EXPECT_EQ(far.commits.size(),count)<<"a lock state that did not move publishes nothing";
    EXPECT_EQ(fabric.bus_err,0u)<<"no write met a held value";
}

TEST_F(Face, LockExpiryIsPublishedBeforeItsNotification)
{
    receive(36);receive(1,Bytes(16));
    commits.clear();heads.clear();
    mbx_model_advance_ms(&fabric,60000);service(100);
    ASSERT_FALSE(adapter.core.locked);ASSERT_FALSE(heads.empty())<<"the unlock notification is sent";
    ASSERT_FALSE(commits.empty())<<"LOCK_HELD falls before the unlock notification: its commit";
    EXPECT_LT(commits.front(),heads.front())<<"LOCK_HELD falls before the unlock notification";
    for(unsigned i=0;i<MBX_N_IF;++i)EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_AECP,MBX_F_AECP_LOCK_HELD_LSB,1),0u);
}

// GET_COUNTERS reads its 33 quadlets through the CTR window of its interface,
// each read bounded.
TEST_F(Face, CountersAreReadThroughTheWindowEachWithinItsBound)
{
    for(unsigned i=0;i<MBX_N_IF;++i){
        auto out=receive(41,target(5,0),0,CTLR,i);
        EXPECT_EQ(get(out,42,4),0xf3fu)<<"counters_valid is quadlet 32";
        for(unsigned q=0;q<32;++q)
            EXPECT_EQ(get(out,46+4*q,4),0x80000000u|(home(5,0)<<24)|(5u<<16)|q)<<"quadlet "<<q<<", the stream's interface";
    }
    EXPECT_EQ(far.requests[MBX_WIN_CTR],33u*MBX_N_IF);
    // a window the datapath never answers: the read gives up at its bound, to the access
    aecp_counters c{};far.reply=MBX_MODEL_HOLD;uint64_t before=accesses;
    EXPECT_FALSE(face.ports.counters(&face,0,5,0,&c));
    EXPECT_EQ(accesses-before,1u+2u+1u+(MBX_WIN_CTR_WAIT_CYCLES+1u))
        <<"busy check, two request words, GO and wait_cycles + 1 status reads, no more";
    EXPECT_EQ(face.unanswered,1u);
    before=accesses;EXPECT_FALSE(face.ports.counters(&face,0,5,0,&c))<<"a request still open refuses the next";
    EXPECT_EQ(accesses-before,1u)<<"refused at the busy check";
    mbx_model_win_expire(&fabric,0,MBX_WIN_CTR);far.reply=MBX_MODEL_SILENT;
    EXPECT_FALSE(face.ports.counters(&face,0,5,0,&c))<<"an unanswered request fails the port";
    far.reply=MBX_MODEL_ANSWER;EXPECT_TRUE(face.ports.counters(&face,0,5,0,&c));
    EXPECT_FALSE(face.ports.counters(&face,MBX_N_IF,5,0,&c))<<"no such interface";
    EXPECT_EQ(face.unanswered,4u);
}

TEST_F(Face, StreamAvbAndFormatAreTheDatapathsWords)
{
    auto out=receive(15,target(6,0));
    EXPECT_EQ(get(out,42,4),0xf2000000u);EXPECT_EQ(get(out,54,8),0x0102030405060708ull);
    EXPECT_EQ(get(out,62,4),12345u);EXPECT_EQ(get(out,66,6),0x91e0f0000101ull);
    EXPECT_EQ(out[72],0x22u);EXPECT_EQ(get(out,74,8),0x8877665544332211ull);EXPECT_EQ(get(out,82,2),2u);
    auto avb=receive(39,target(9,0));
    EXPECT_EQ(get(avb,42,8),0x0123456789abcdefull);EXPECT_EQ(get(avb,50,4),123456u);
    EXPECT_EQ(avb[54],9u);EXPECT_EQ(avb[55],0x7au);EXPECT_EQ(avb[59],3u);EXPECT_EQ(get(avb,60,2),2u);
    // Milan v1.2 5.3.7.3: an output whose licence the SRP owner published streams
    Bytes b=target(6,0,12);put(b,4,get(desc(6).defaults+74,8),8);
    ASSERT_TRUE(mbx_pub_licence(home(6,0),1u));receive(8,b,12);
    ASSERT_TRUE(mbx_pub_licence(home(6,0),0u));receive(8,b);
    // the verdict passes only as exactly 3 in its low byte
    far.verdict=7;receive(8,b,7);far.verdict=1;receive(8,b,7);far.verdict=0x103;receive(8,b);
    // an observation the datapath does not answer: the running check itself cannot be made
    far.reply=MBX_MODEL_SILENT;receive(8,b,10);receive(15,target(6,0),10);receive(39,target(9,0),10);
    EXPECT_GE(face.unanswered,3u);
    // a read that fails at any word fails the whole observation
    aecp_stream_info s{};aecp_avb_info v{};
    for(unsigned answered:{0u,1u,2u,5u}){
        unsigned left=answered;
        mbx_model_far partial{&left,[](void *p,unsigned,unsigned,const uint32_t *,uint64_t *d){
            auto &n=*static_cast<unsigned*>(p);*d=0;if(n==0)return MBX_MODEL_SILENT;--n;return MBX_MODEL_ANSWER;},nullptr};
        mbx_model_far_bind(&fabric,&partial);
        if(answered<3){EXPECT_FALSE(face.ports.avb(&face,0,0,&v))<<"AVB word "<<answered<<" unanswered";}
        left=answered;EXPECT_FALSE(face.ports.stream(&face,0,6,0,&s))<<"stream word "<<answered<<" unanswered";
        mbx_model_far_bind(&fabric,&side);
    }
    EXPECT_FALSE(face.ports.format(&face,6,0x7fff,0))<<"no such descriptor";
}

namespace {
//! A GET_AS_PATH command (IEEE 1722.1-2021 7.4.41.1): descriptor_index, then reserved.
Bytes as_path(unsigned index) { Bytes b(4);put(b,0,index,2);return b; }
//! AVB_INTERFACE i on core: the model's own, else its AVB_INTERFACE 0 rekeyed to i (the shipping 1x1 model holds one,
//! so a second interface's is the first's, rekeyed, as a second AVB interface would be), its own key back at the end.
struct AvbInterface {
    aecp &core;
    aecp_descriptor *moved=nullptr;
    AvbInterface(const AvbInterface&)=delete;
    AvbInterface &operator=(const AvbInterface&)=delete;
    explicit AvbInterface(aecp &c):core(c) {}
    ~AvbInterface() { if(moved!=nullptr){moved->index=0;aecp_index(&core);} }
    void serve(unsigned i) {
        const auto index=static_cast<uint16_t>(i);
        if(moved==nullptr){
            if(aecp_find(&core,core.configuration,9,index)!=nullptr)return;
            moved=aecp_find(&core,core.configuration,9,0);
        }
        moved->index=index;aecp_index(&core);
    }
};
}

// GET_AS_PATH (IEEE 1722.1-2021 7.4.41; Milan v1.2 5.4.2.24; #897) is the datapath's sequence: the count, then each
// ClockIdentity by its ordinal, through the GSI window (kind 2) of the AVB interface's own interface. The response is
// SUCCESS at every count, its count and path_sequence the datapath's in order, control_data_length 16 + 8 an entry.
TEST_F(Face, AsPathIsTheDatapathsSequenceThroughItsOwnWindow)
{
    AvbInterface avb(adapter.core);
    for(unsigned i=0;i<MBX_N_IF;++i){
        avb.serve(i);
        for(unsigned n:{0u,1u,3u,8u}){
            std::vector<uint64_t> path;
            for(unsigned k=0;k<n;++k)path.push_back(0x001bc5fffe000000ull|(uint64_t{i}<<16)|(uint64_t{n}<<8)|k);
            far.asp.at(i)=path;far.asked.clear();
            auto out=receive(40,as_path(i),0,CTLR,i);
            EXPECT_EQ(get(out,36,2),0x28u)<<"a GET_AS_PATH response";
            EXPECT_EQ(get(out,38,2),i)<<"its descriptor_index";
            EXPECT_EQ(get(out,40,2),n)<<"the count, the datapath's";
            EXPECT_EQ(get(out,16,2)&0x7ffu,16u+8u*n)<<"control_data_length 16 + 8 a ClockIdentity";
            for(unsigned k=0;k<n;++k)EXPECT_EQ(get(out,42+8*k,8),path[k])<<"entry "<<k<<" in order";
            for(const auto &q:far.asked)EXPECT_EQ(q[0],i)<<"read through its own interface's window";
            ASSERT_EQ(far.asked.size(),1u+n)<<"the count, then each entry once";
            for(unsigned k=0;k<=n;++k){
                const auto &q=far.asked[k];
                EXPECT_EQ(q[1],9u|(i<<16))<<"of its AVB_INTERFACE";
                if(k==0){EXPECT_EQ(q[2],2u)<<"the count first, kind 2 selector 0";}
                else{EXPECT_EQ(q[2],2u|(8u<<4)|((k-1u)<<8))<<"entry "<<k-1u<<" at selector 8, by its ordinal";}
            }
        }
    }
    EXPECT_EQ(face.unanswered,0u);
}

// The bound (AECP_PATH_ITEMS, the core's capacity): a count at it is carried whole; a count past it fails the port at
// the count, reading no entry, for the response could not carry the pathSequence (IEEE 1722.1-2021 7.4.41.2).
TEST_F(Face, AsPathCarriesItsWholeBoundAndFailsACountPastIt)
{
    AvbInterface avb(adapter.core);
    for(unsigned i=0;i<MBX_N_IF;++i){
        avb.serve(i);
        std::vector<uint64_t> path(AECP_PATH_ITEMS);
        for(unsigned k=0;k<AECP_PATH_ITEMS;++k)path[k]=0x0200fffe00000000ull|(uint64_t{i}<<16)|k;
        far.asp.at(i)=path;
        auto out=receive(40,as_path(i),0,CTLR,i);
        EXPECT_EQ(get(out,40,2),AECP_PATH_ITEMS)<<"AECP_PATH_ITEMS entries are carried";
        for(unsigned k=0;k<AECP_PATH_ITEMS;++k)EXPECT_EQ(get(out,42+8*k,8),path[k])<<"entry "<<k;
        const auto index=static_cast<uint16_t>(i);
        for(uint64_t count:{uint64_t{AECP_PATH_ITEMS}+1u,uint64_t{1}<<32}){
            far.asp_count=count;far.asked.clear();
            std::array<uint64_t,AECP_PATH_ITEMS> v{};
            size_t n=7;
            EXPECT_FALSE(face.ports.path(&face,i,index,v.data(),v.size(),&n))<<"a count past the bound fails the port";
            EXPECT_EQ(far.asked.size(),1u)<<"no entry is read past the bound";
            EXPECT_EQ(n,7u)<<"a failed port reports no count";
        }
        far.asp_count=~0ull;
        std::array<uint64_t,3> small{};
        size_t n=0;
        far.asp.at(i).resize(small.size());
        EXPECT_TRUE(face.ports.path(&face,i,index,small.data(),small.size(),&n))<<"a count at the capacity is carried";
        EXPECT_EQ(n,small.size());
        far.asp.at(i).resize(small.size()+1u);far.asked.clear();
        EXPECT_FALSE(face.ports.path(&face,i,index,small.data(),small.size(),&n))<<"one past the capacity fails the port";
        EXPECT_EQ(far.asked.size(),1u)<<"no entry is read past the capacity";
    }
    EXPECT_EQ(face.unanswered,0u)<<"a refused count is an answered read";
}

// A window that does not answer, at the count or at any entry, fails the port at that word: nothing after it is read,
// and the read is counted unanswered (mbx_win_read's bound), as for GET_AVB_INFO's.
TEST_F(Face, AnUnansweredAsPathWordFailsItsPortThere)
{
    struct Partial {Far *far;unsigned left;unsigned calls;};
    for(unsigned i=0;i<MBX_N_IF;++i){
        far.asp.at(i)={0x0011223344556677ull,0x8899aabbccddeeffull,0x0123456789abcdefull};
        const auto index=static_cast<uint16_t>(i);
        for(unsigned answered=0;answered<=4u;++answered){
            Partial s{&far,answered,0};
            mbx_model_far partial{&s,[](void *p,unsigned w_i,unsigned w,const uint32_t *r,uint64_t *d){
                auto &q=*static_cast<Partial*>(p);++q.calls;
                if(q.left==0){*d=0;return MBX_MODEL_SILENT;}
                --q.left;return Far::answer(q.far,w_i,w,r,d);},nullptr};
            mbx_model_far_bind(&fabric,&partial);
            std::array<uint64_t,AECP_PATH_ITEMS> v{};
            size_t n=9;
            const uint32_t before=face.unanswered;
            const bool ok=face.ports.path(&face,i,index,v.data(),v.size(),&n);
            mbx_model_far_bind(&fabric,&side);
            if(answered==4u){
                EXPECT_TRUE(ok)<<"every word answered";EXPECT_EQ(n,3u);
                EXPECT_EQ(v[2],0x0123456789abcdefull);EXPECT_EQ(s.calls,4u);
                continue;
            }
            EXPECT_FALSE(ok)<<(answered==0?"the count unanswered fails the port":"an entry unanswered fails the port");
            EXPECT_EQ(s.calls,answered+1u)<<"nothing is read after the word with no answer";
            EXPECT_EQ(face.unanswered-before,1u)<<"the read is counted unanswered";
            EXPECT_EQ(n,9u)<<"a failed port reports no count";
        }
    }
}

// #923: an accepted ADD or REMOVE_AUDIO_MAPPINGS runs the release processor's transaction on interface 0's EDIT window
// (KL_aecp_engine's transaction face; Milan v1.2 5.4.2.27, 5.4.2.28): begin, each record validated, the commit begun,
// each record committed, finished. EDIT_REQ is written once a transaction, the record as its two wire quadlets and
// the value lane not at all; the datapath's store and GET_AUDIO_MAP then hold the same mappings.
TEST_F(Face, AnEditIsTheReleasesTransactionOnTheEditWindow)
{
    using P=std::vector<unsigned>;
    edit_req_writes=edit_value_writes=0;
    receive(44,mappings(14,{{0,1,1,0},{0,2,2,0}}));
    EXPECT_EQ(phases(),(P{0,4,4,1,5,5,2}))<<"begin, validate each record, begin the commit, commit each, finish";
    EXPECT_EQ(ordinals(),(P{0,0,1,0,0,1,0}))<<"each record's beat names its record";
    ASSERT_EQ(far.beats.size(),7u)<<"seven beats for two records";
    for(auto &b:far.beats){
        EXPECT_EQ(b.type,14u)<<"EDIT_REQ names the port";EXPECT_EQ(b.index,0u)<<"EDIT_REQ names the port";
        EXPECT_FALSE(b.remove)<<"an ADD is no REMOVE";EXPECT_EQ(b.count,2u)<<"COUNT the records";
    }
    EXPECT_EQ(far.beats[1].r,(aecp_mapping{0,1,1,0}))<<"the record as its two wire quadlets";
    EXPECT_EQ(far.beats[5].r,(aecp_mapping{0,2,2,0}))<<"the record as its two wire quadlets";
    EXPECT_EQ(edit_req_writes,1u)<<"EDIT_REQ written once a transaction";
    EXPECT_EQ(edit_value_writes,0u)<<"the value lane is not an edit's";
    agree(14);
    far.beats.clear();receive(45,mappings(14,{{0,1,1,0}}));
    EXPECT_EQ(phases(),(P{0,4,1,5,2}));
    ASSERT_EQ(far.beats.size(),5u)<<"five beats for one record";
    EXPECT_TRUE(far.beats[0].remove&&far.beats[3].remove)<<"REMOVE names a REMOVE_AUDIO_MAPPINGS";
    agree(14);
    far.beats.clear();receive(44,mappings(15,{{0,3,3,0}}));
    EXPECT_EQ(phases(),(P{0,4,1,5,2}))<<"an output port's edit";agree(15);
    far.beats.clear();receive(44,mappings(15,{{0,3,3,0}}));
    EXPECT_TRUE(far.beats.empty())<<"an edit that changes nothing writes no beat";
    EXPECT_EQ(face.unanswered,0u);EXPECT_EQ(fabric.bus_err,0u)<<"no write met a held window";
}

// #923: the store's refusal aborts the transaction and moves nothing: a refused record or commit-begin answers
// BAD_ARGUMENTS, a refused begin (no dynamic map there) NOT_SUPPORTED, as the release's processor answered them
TEST_F(Face, ARefusedBeatAbortsAndNothingMoves)
{
    receive(44,mappings(14,{{0,1,1,0}}));
    struct Case { unsigned phase,rec,status; std::vector<unsigned> beats; const char *what; };
    for(auto &c:std::vector<Case>{{4,1,7,{0,4,4,3},"a refused record aborts"},
                                 {1,0,7,{0,4,4,1,3},"a refused commit-begin aborts"},
                                 {0,0,11,{0,3},"a refused begin aborts"}}){
        far.beats.clear();far.mute=[c](const Far::Beat &b){return b.phase==c.phase&&b.rec==c.rec?1u:0u;};
        auto out=receive(44,mappings(14,{{0,2,2,0},{0,3,3,0}}),c.status);
        EXPECT_EQ(get(out,16,2)>>11,c.status)<<c.what<<": the store's verdict is the command's";
        EXPECT_EQ(phases(),c.beats)<<c.what;
        EXPECT_EQ((far.live[{14u,0u}]),(std::vector<aecp_mapping>{{0,1,1,0}}))<<c.what<<": the store keeps its mappings";
        EXPECT_EQ(maps[0].count,1u)<<c.what<<": the map keeps its mappings";
        far.mute=nullptr;
    }
    far.dynamic.clear();far.beats.clear();receive(45,mappings(14,{{0,1,1,0}}),11);
    EXPECT_EQ(phases(),(std::vector<unsigned>{0,3}))<<"a port with no dynamic map in the store";
    far.dynamic={{14,0},{15,0}};agree(14);
}

// #923: a datapath that does not answer. The store's edit face waits for the restore's terminal and its boot sweep,
// so a begin with no answer is asked once more. No answer before the commit is begun aborts and answers
// ENTITY_MISBEHAVING, nothing moved; once it is begun the store holds the reservation and takes each commit and the
// finish, so only a reply is lost: the edit stands in the map as in the store, and each unanswered beat is counted.
TEST_F(Face, AnUnansweredEditFailsUntilItsCommitIsReserved)
{
    using P=std::vector<unsigned>;
    unsigned left=1;
    far.mute=[&left](const Far::Beat &b){if(b.phase!=0u||left==0u)return 0u;--left;return 2u;};
    receive(44,mappings(14,{{0,1,1,0}}));
    EXPECT_EQ(phases(),(P{0,4,1,5,2}))<<"a begin the boot sweep holds is asked once more";
    EXPECT_EQ(face.unanswered,1u)<<"each unanswered beat is counted";
    far.mute=nullptr;agree(14);
    for(auto &[phase,beats]:std::vector<std::pair<unsigned,P>>{{0u,P{3}},{4u,P{0,3}},{1u,P{0,4,3}}}){
        far.beats.clear();auto before=face.unanswered;
        far.mute=[phase=phase](const Far::Beat &b){return b.phase==phase?2u:0u;};
        receive(44,mappings(14,{{0,2,2,0}}),10);
        EXPECT_EQ(phases(),beats)<<"no answer before the commit is reserved aborts";
        EXPECT_EQ(face.unanswered,before+(phase==0u?2u:1u))<<"each unanswered beat is counted";
        EXPECT_EQ(maps[0].count,1u)<<"no answer before the commit is reserved moves nothing";
        far.mute=nullptr;agree(14);
    }
    for(unsigned phase:{5u,2u}){
        far.beats.clear();auto before=face.unanswered;
        far.mute=[phase](const Far::Beat &b){return b.phase==phase?2u:0u;};
        receive(44,mappings(14,{{0,uint16_t(phase),uint16_t(phase),0}}));
        EXPECT_EQ(face.unanswered,before+1u)<<"an unanswered beat after the reserved commit is counted";
        EXPECT_EQ(maps[0].count,phase==5u?2u:3u)<<"after the reserved commit, the edit stands";
        far.mute=nullptr;agree(14);
    }
}

// #923: a reply lost after the reserved commit-begin, whichever record's: the store took the commit, so a two-record
// ADD answers SUCCESS with both mappings in the map and in the store, a REMOVE leaves neither in either, and the lost
// reply is counted. A face that stops committing at a lost reply would leave the store short of the map.
TEST_F(Face, ALostReplyAfterTheReservedCommitLeavesTheStoreAndTheMapAgreeing)
{
    std::vector<aecp_mapping> two{{0,1,1,0},{0,2,2,0}};
    for(unsigned rec:{1u,0u}){
        for(unsigned cmd:{44u,45u}){
            auto before=face.unanswered;
            far.mute=[rec](const Far::Beat &b){return b.phase==5u&&b.rec==rec?2u:0u;};
            auto out=receive(cmd,mappings(14,two));far.mute=nullptr;
            EXPECT_EQ(get(out,16,2)>>11,0u)<<"the reserved edit answers SUCCESS";
            EXPECT_EQ(face.unanswered,before+1u)<<"the lost reply is counted";
            EXPECT_EQ(maps[0].count,cmd==44u?2u:0u)<<"the edit stands in the map";
            agree(14);
        }
    }
}

// #923: the store takes the mappings that change the map as the core picks them, not the command's first ones: an ADD
// of a held and a new mapping validates and commits the new one alone, and a REMOVE naming a mapping twice commits
// each distinct mapping once. GET_AUDIO_MAP and the store then hold the same mappings.
TEST_F(Face, AnEditCommitsTheMappingsTheCorePicksAndNoOthers)
{
    using M=std::vector<aecp_mapping>;
    aecp_mapping held{0,1,1,0},fresh{0,2,2,0};
    auto records=[this](unsigned phase){M v;for(auto &b:far.beats)if(b.phase==phase)v.push_back(b.r);return v;};
    receive(44,mappings(14,{held}));agree(14);
    far.beats.clear();receive(44,mappings(14,{held,fresh}));
    EXPECT_EQ(records(4),(M{fresh}))<<"the records the core picked are validated";
    EXPECT_EQ(records(5),(M{fresh}))<<"the records the core picked are committed";
    ASSERT_FALSE(far.beats.empty());EXPECT_EQ(far.beats.front().count,1u)<<"COUNT the records the core picked";
    EXPECT_EQ(maps[0].count,2u);agree(14);
    far.beats.clear();receive(45,mappings(14,{held,held,fresh}));
    EXPECT_EQ(records(4),(M{held,fresh}))<<"the records the core picked are validated";
    EXPECT_EQ(records(5),(M{held,fresh}))<<"the records the core picked are committed";
    ASSERT_FALSE(far.beats.empty());EXPECT_EQ(far.beats.front().count,2u)<<"COUNT the records the core picked";
    EXPECT_EQ(maps[0].count,0u);agree(14);
}

// #923: the restore's commit with a reply lost after its commit-begin: a removal of the reset set the store holds
// (the restored map empty) or an addition of the restored set, its first or second record's reply lost. The store took
// each, so when AECP opens GET_AUDIO_MAP answers what the store holds, and the lost reply is counted.
TEST_F(Face, ALostReplyInTheRestoresCommitLeavesTheStoreAndTheMapAgreeing)
{
    std::array<aecp_mapping,2> defaults{{{0,0,0,0},{0,1,1,0}}};
    auto &m=maps[0];m.defaults=defaults.data();m.default_count=2;
    aecp_mapping in[]={{0,3,1,0},{0,2,2,0}};
    struct Case { bool remove; unsigned rec; size_t restored; };
    for(auto c:std::vector<Case>{{true,1,0},{true,0,0},{false,1,2},{false,0,2}}){
        adapter.core.open=false;ASSERT_TRUE(aecp_restore_defaults(&adapter.core));
        far.live[{14u,0u}]={defaults.begin(),defaults.end()};
        ASSERT_EQ(aecp_map_restore(&adapter.core,&m,c.restored!=0u?in:nullptr,c.restored),0u);
        auto before=face.unanswered;
        far.mute=[c](const Far::Beat &b){return b.phase==5u&&b.rec==c.rec&&b.remove==c.remove?2u:0u;};
        aecp_restore_commit(&adapter.core);far.mute=nullptr;
        EXPECT_EQ(face.unanswered,before+1u)<<"the lost reply is counted";
        EXPECT_EQ(m.count,c.restored)<<"the restored map stands";
        adapter.core.open=true;agree(14);
    }
}

// #923: the restored maps reach the datapath's store through the EDIT window before AECP opens: the reset set it
// holds removed, then the restored set added; GET_AUDIO_MAP then answers what the store holds
TEST_F(Face, RestoredMapsReachTheStoreThroughTheEditWindow)
{
    std::array<aecp_mapping,2> defaults{{{0,0,0,0},{0,1,1,0}}};
    auto &m=maps[0];m.defaults=defaults.data();m.default_count=2;
    adapter.core.open=false;ASSERT_TRUE(aecp_restore_defaults(&adapter.core));
    far.live[std::make_pair(14u,0u)]={defaults.begin(),defaults.end()};
    aecp_mapping in[]={{0,3,1,0},{0,2,2,0}};ASSERT_EQ(aecp_map_restore(&adapter.core,&m,in,2),0u);
    aecp_restore_commit(&adapter.core);
    EXPECT_EQ(phases(),(std::vector<unsigned>{0,4,4,1,5,5,2,0,4,4,1,5,5,2}))
        <<"the reset set removed, then the restored set added";
    ASSERT_FALSE(far.beats.empty())<<"the restored map reaches the store";
    EXPECT_TRUE(far.beats.front().remove)<<"the reset set removed first";
    EXPECT_FALSE(far.beats.back().remove)<<"then the restored set added";
    adapter.core.open=true;agree(14);
}

// The running check reads one GSI word a stream, selector 0, whose answer proves the window answers; bound and
// running are their owners' (#894). A SET_CONFIGURATION naming the index in force still answers STREAM_IS_RUNNING
// while an output streams, and ENTITY_MISBEHAVING while its observation cannot be made (Milan v1.2 5.4.2.5; IEEE
// 1722.1-2021 7.4.7). GET_STREAM_INFO reads its six.
TEST_F(Face, TheRunningCheckReadsOneWindowWordAStream)
{
    unsigned streams=0;
    for(const auto &d:descriptors)if((d.type==5||d.type==6)&&d.configuration==adapter.core.configuration)++streams;
    ASSERT_GT(streams,0u);
    Bytes config(4);
    far.selectors.clear();receive(6,config);
    EXPECT_EQ(far.selectors,std::vector<unsigned>(streams,0u))<<"one word a stream, selector 0";
    far.selectors.clear();receive(15,target(6,0));
    EXPECT_EQ(far.selectors,(std::vector<unsigned>{0,2,3,4,5,6}))<<"GET_STREAM_INFO reads its six";
    ASSERT_TRUE(mbx_pub_licence(home(6,0),1u));receive(6,config,12);
    ASSERT_TRUE(mbx_pub_licence(home(6,0),0u));receive(6,config);
    far.reply=MBX_MODEL_SILENT;receive(6,config,10);
}

// A SET_CONFIGURATION that names the index in force moves no stream: its commit carries the settings alone and
// writes no stream entry. One that moves the index writes every stream entry of the configuration it names, and
// moving back writes them again (#894; aecp.h, changed).
TEST_F(Face, OnlyAMovedConfigurationIndexWritesTheStreamEntries)
{
    Bytes config(4);
    entries=0;commits.clear();receive(6,config);
    EXPECT_EQ(entries,0u)<<"the index in force writes no stream entry";
    ASSERT_FALSE(commits.empty())<<"its settings are committed";
    EXPECT_EQ(at(taken(0),MBX_FACE_REG_F_AECP,MBX_F_AECP_DYN_DIRTY_LSB,1),1u)<<"the override is a persisted setting";
    // the streams are configuration 1's, each another format
    model.configurations=2;
    std::vector<aecp_descriptor*> moved;
    for(auto &d:descriptors)if((d.type==5||d.type==6)&&d.configuration==0){d.configuration=1;moved.push_back(&d);}
    ASSERT_FALSE(moved.empty());aecp_index(&adapter.core);
    for(auto *d:moved)put(d->value+74,get(d->value+74,8)^0x1000,8);
    put(config,2,1,2);entries=0;receive(6,config);
    EXPECT_GT(entries,0u)<<"a moved index writes the stream entries";
    for(auto *d:moved){
        const auto &blk=taken(home(d->type,d->index));uint64_t format=get(d->value+74,8);
        EXPECT_EQ(d->type==5?at64(blk,SNK+16*d->index+MBX_FACE_SNK_REG_F_FMT_IN_LO,SNK+16*d->index+MBX_FACE_SNK_REG_F_FMT_IN_HI)
                            :at64(blk,SRC+16*d->index+MBX_FACE_SRC_REG_F_FMT_OUT_LO,SRC+16*d->index+MBX_FACE_SRC_REG_F_FMT_OUT_HI),
                  format)<<"stream "<<d->type<<"/"<<d->index<<": the configuration it names";
    }
    entries=0;receive(6,config);EXPECT_EQ(entries,0u)<<"the same index again changes nothing";
    for(auto *d:moved)d->configuration=0;
    aecp_index(&adapter.core);put(config,2,0,2);entries=0;receive(6,config);
    EXPECT_GT(entries,0u)<<"moving back writes them again";
}

// A commit the datapath does not acknowledge within the bound. The change
// waits undone and the command answers IN_PROGRESS with the value in force;
// reads meanwhile report it, and a second change is refused, writing nothing.
// Not taken within AECP_WAIT_MS, the command answers ENTITY_MISBEHAVING and
// notifies no one. Once the late acknowledgement frees the block it is
// published again, whole, with the value in force, so the datapath ends where
// the controllers were told; the next change is committed and acknowledged
// before its response (#665; docs/ARCHITECTURE_HW_SW_SPLIT.md section 1; Milan
// v1.2 5.4.5.2; IEEE 1722.1-2021 7.5.2, 9.3.2.6).
TEST_F(Face, ALateCommitIsOwedAndPublishedAgainWhole)
{
    receive(36,{},0,CTLR+1);   // a controller that a success would notify
    far.ack=false;Bytes identify=target(26,0,5);identify[4]=255;
    heads.clear();auto in=receive(24,identify,AECP_IN_PROGRESS);
    EXPECT_EQ(in[42],0u)<<"IN_PROGRESS reports the IDENTIFY in force";
    EXPECT_EQ(heads.size(),1u)<<"IN_PROGRESS alone: no notification promises the held value";
    EXPECT_EQ(face.late,MBX_N_IF)<<"no acknowledgement within MBX_FACE_ACK_CYCLES, on any interface";
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_TRUE(face.owed[i]);EXPECT_TRUE(mbx_face_busy(i));
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),255u)<<"the held block carries it";
    }
    EXPECT_EQ(adapter.core.identify,0u)<<"the change waits undone";
    EXPECT_EQ(receive(25,target(26,0))[42],0u)<<"GET_CONTROL reports the value in force";
    EXPECT_EQ(receive(4,{0,0,0,0,0,26,0,0})[42+108],0u)<<"so does READ_DESCRIPTOR";
    const auto held=far.commits.size();heads.clear();
    EXPECT_EQ(receive(24,identify,AECP_ENTITY_MISBEHAVING,CTLR+1)[42],0u)
        <<"a second change while one waits is refused, with the value in force";
    EXPECT_EQ(far.commits.size(),held)<<"and writes nothing";
    EXPECT_EQ(fabric.bus_err,0u)<<"so meets no held value";
    EXPECT_EQ(heads.size(),1u)<<"and notifies no one";
    EXPECT_TRUE(aecp_face_poll(&face))<<"owed while the block is held";
    // the bound passes, 20 ms of it in the four commands above
    heads.clear();mbx_model_advance_ms(&fabric,AECP_WAIT_MS-21);service();
    EXPECT_TRUE(heads.empty())<<"it waits its whole bound";
    mbx_model_advance_ms(&fabric,1);service();
    ASSERT_EQ(heads.size(),1u)<<"one final response, no notification";
    auto out=mbx_model_tx_frame(&fabric,fabric.tx_sent-1);ASSERT_NE(out,nullptr);
    EXPECT_EQ(get(out->bytes+16,2)>>11,AECP_ENTITY_MISBEHAVING);EXPECT_EQ(out->bytes[42],0u)<<"with the value in force";
    EXPECT_EQ(get(out->bytes+26,8),CTLR);EXPECT_EQ(get(out->bytes+36,2),24u);
    EXPECT_EQ(adapter.core.identify,0u)<<"the change stays undone";
    // the late acknowledgement: published again, whole, with the value in force
    far.ack=true;
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_TRUE(mbx_face_busy(i))<<"the late commit is still held";
        mbx_model_face_ack(&fabric,i);
        EXPECT_EQ(aecp_face_poll(&face),i+1u<MBX_N_IF)<<"owed while another interface's block is held, "
                                                        "published again once each block is free";
    }
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),0u)
            <<"the datapath ends at the value the controllers were told";
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_CTRL,MBX_F_CTRL_READY_LSB,1),1u);
        EXPECT_FALSE(face.owed[i]);
    }
    // recovered: the next change is committed and acknowledged before its response
    receive(24,identify);EXPECT_EQ(adapter.core.identify,255u);
    commits.clear();heads.clear();
    auto count=far.commits.size();identify[4]=0;receive(24,identify);
    EXPECT_EQ(far.commits.size()-count,MBX_N_IF)<<"one commit per interface";
    ASSERT_EQ(heads.size(),2u)<<"the response, then its notification";
    EXPECT_LT(commits.back(),heads.front())<<"committed before the response";
    EXPECT_LT(far.taken_at.back(),heads.front())<<"taken by the datapath before the response";
    EXPECT_EQ(face.late,MBX_N_IF)<<"and acknowledged within the bound";
    for(unsigned i=0;i<MBX_N_IF;++i)
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),0u)<<"with the value now in force";
    EXPECT_EQ(mbx_face_commit(MBX_N_IF),MBX_STATUS_BAD);EXPECT_FALSE(mbx_face_busy(MBX_N_IF));
    EXPECT_FALSE(mbx_face_write(MBX_N_IF,MBX_FACE_REG_F_CTRL,1));
    EXPECT_FALSE(mbx_face_write_source(0,MBX_N_PUB_SOURCES,MBX_FACE_SRC_REG_F_PT_OFFSET,1));
    EXPECT_FALSE(mbx_face_write_sink(0,MBX_N_PUB_SINKS,MBX_FACE_SNK_REG_F_FMT_IN_LO,1));
    uint64_t d=0;const uint32_t r[MBX_WIN_REQUEST_WORDS]{};
    EXPECT_EQ(mbx_win_read(MBX_N_IF,MBX_WIN_CTR,r,&d),MBX_STATUS_BAD);
    EXPECT_EQ(mbx_win_read(0,MBX_WINDOWS,r,&d),MBX_STATUS_BAD);
    EXPECT_FALSE(mbx_pub_licensed(MBX_N_IF,0));EXPECT_FALSE(mbx_pub_licensed(0,MBX_N_PUB_SOURCES));
    far.ack=false;ASSERT_EQ(mbx_face_commit(0),MBX_STATUS_BAD);
    EXPECT_EQ(mbx_face_commit(0),MBX_STATUS_FULL)<<"a commit that waits refuses the next";
    mbx_model_face_ack(&fabric,0);
}

// A commit the stream's own interface acknowledges late, but within
// AECP_WAIT_MS. The command answers IN_PROGRESS at once; reads, and a
// notification that falls due meanwhile, report the values in force, and
// nothing is written to any interface. Once the datapath takes the change it
// is done again and answered SUCCESS, then notified, and the notification that
// waited follows with the value now in force (#665; Milan v1.2 5.4.5.2, Table
// 5.22; IEEE 1722.1-2021 7.4, 7.5.2).
TEST_F(Face, APendingChangeIsAnsweredOnceTheDatapathTakesIt)
{
    receive(36,{},0,CTLR+1);
    const unsigned source=home(6,0);far.deaf=1u<<source;
    Bytes info=target(6,0,84);put(info,4,0x20000000,4);put(info,24,4321,4);
    heads.clear();auto in=receive(14,info,AECP_IN_PROGRESS);
    EXPECT_NE(get(in,62,4),4321u)<<"IN_PROGRESS reports the latency in force";
    EXPECT_EQ(heads.size(),1u)<<"IN_PROGRESS alone";
    EXPECT_TRUE(mbx_face_busy(source));
    EXPECT_EQ(at(taken(source),SRC+MBX_FACE_SRC_REG_F_PT_OFFSET,0,32),4321u)<<"the held block carries it";
    EXPECT_NE(adapter.core.cfg.latency[0],4321u)<<"the change waits undone";
    EXPECT_NE(get(receive(15,target(6,0)),62,4),4321u)<<"GET_STREAM_INFO reports the latency in force";
    const uint32_t from=fabric.tx_sent;aecp_changed(&adapter.core,6,0,1u);service(20);
    auto infos=[&](uint32_t k0,uint64_t latency){unsigned n=0;
        for(uint32_t k=k0;k<fabric.tx_sent;++k){auto f=mbx_model_tx_frame(&fabric,k);
            if(f!=nullptr&&f->bytes[14]==0xfb&&get(f->bytes+36,2)==0x800fu&&get(f->bytes+62,4)==latency)++n;}
        return n;};
    EXPECT_EQ(fabric.tx_sent,from)<<"a notification that falls due meanwhile waits for the change";
    auto count=far.commits.size();
    Bytes format=target(5,0,12);put(format,4,get(desc(5).value+74,8),8);
    receive(8,format,AECP_ENTITY_MISBEHAVING,CTLR+1);
    EXPECT_EQ(far.commits.size(),count)<<"a second change is refused, writing nothing";
    // the store's status meanwhile is owed, not written, while the change waits undone
    count=far.commits.size();aecp_face_status(&face,face.restore,face.nvm+1,face.dirty);
    EXPECT_EQ(far.commits.size(),count)<<"nothing is written while a change waits";
    // taken: the response, then its notification, then the one that waited
    far.deaf=0;mbx_model_face_ack(&fabric,source);
    const uint32_t after=fabric.tx_sent;service();
    ASSERT_GE(fabric.tx_sent-after,3u)<<"the response, its notification and the notification that waited";
    auto response=mbx_model_tx_frame(&fabric,after),notice=mbx_model_tx_frame(&fabric,after+1);
    EXPECT_EQ(get(response->bytes+36,2),14u);EXPECT_EQ(get(response->bytes+16,2)>>11,0u);
    EXPECT_EQ(get(response->bytes+62,4),4321u);EXPECT_EQ(get(response->bytes+26,8),CTLR);
    EXPECT_EQ(get(notice->bytes+36,2),0x800eu)<<"its notification follows the response";
    EXPECT_EQ(get(notice->bytes+26,8),CTLR+1);
    EXPECT_EQ(adapter.core.cfg.latency[0],4321u);
    EXPECT_EQ(infos(after,4321u),1u)<<"the notification that waited reports the latency now in force";
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_FALSE(face.owed[i]);
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_NVM,0,32),face.nvm)<<"the status that waited reaches every interface";
    }
    EXPECT_EQ(at(taken(source),SRC+MBX_FACE_SRC_REG_F_PT_OFFSET,0,32),4321u)<<"and the latency stays in force";
}

// One interface acknowledges and the last does not: the change waits, then
// fails. The interface that took it is given the value in force again at once,
// the other when its late acknowledgement frees its block, so no interface
// keeps a value no controller was told of; no change is taken until then (#665).
TEST_F(Face, APartialAcknowledgementFailsTheChangeUntilEveryInterfaceTakesIt)
{
    const unsigned deaf=MBX_N_IF-1u;far.deaf=1u<<deaf;
    Bytes identify=target(26,0,5);identify[4]=255;receive(24,identify,AECP_IN_PROGRESS);
    EXPECT_EQ(face.late,1u)<<"one interface did not acknowledge";
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),255u)<<"every interface is given the value";
        EXPECT_EQ(face.owed[i],i==deaf)<<"only the interface that did not acknowledge owes it";
        EXPECT_EQ(mbx_face_busy(i),i==deaf)<<"and holds it";
    }
    Bytes format=target(5,0,12);put(format,4,get(desc(5).value+74,8),8);
    auto count=far.commits.size();receive(8,format,AECP_ENTITY_MISBEHAVING);
    EXPECT_EQ(far.commits.size(),count)<<"a stream's change on its own interface ("<<home(5,0)<<") waits too, writing nothing";
    mbx_model_advance_ms(&fabric,AECP_WAIT_MS);service();
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),i==deaf?255u:0u)
            <<(i==deaf?"the held block still carries it":"the interface that took it is given the value in force again");
    }
    far.deaf=0;mbx_model_face_ack(&fabric,deaf);
    ASSERT_FALSE(mbx_face_busy(deaf));
    EXPECT_FALSE(face.ports.applied(&face))<<"an owed interface is not applied while its block is free";
    receive(24,identify,AECP_ENTITY_MISBEHAVING);
    EXPECT_EQ(adapter.core.identify,0u)<<"refused until the owed interface is published again";
    EXPECT_FALSE(face.owed[deaf])<<"the poll published it again";
    EXPECT_EQ(at(taken(deaf),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),0u)<<"whole, with the value in force";
    EXPECT_TRUE(face.ports.applied(&face));
    receive(24,identify);
    for(unsigned i=0;i<MBX_N_IF;++i)EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),255u);
}

// A datapath that never acknowledges. The change waits its bound and fails;
// IN_PROGRESS and the failure each leave within the service bound. Every change
// after it is refused within the service bound, writing nothing and notifying
// no one; reads are answered. A lock that expires meanwhile is released at
// sixty seconds, and its LOCK_ENTITY notification is sent once its LOCK_HELD
// is taken (#665; Milan v1.2 5.4.2.2, Table 5.22).
TEST_F(Face, AMissingAcknowledgementFailsTheChangeAndRefusesEveryOther)
{
    receive(36);receive(36,{},0,CTLR+1);receive(1,Bytes(16));
    far.ack=false;Bytes identify=target(26,0,5);identify[4]=255;
    heads.clear();const uint64_t start=ns;receive(24,identify,AECP_IN_PROGRESS);
    ASSERT_EQ(heads.size(),1u);
    EXPECT_LE(heads.front()-start+1000100,aecp_service_limit_ns)<<"IN_PROGRESS within the service bound";
    heads.clear();mbx_model_advance_ms(&fabric,AECP_WAIT_MS);const uint64_t due=ns;service();
    ASSERT_EQ(heads.size(),1u)<<"the failure alone";
    EXPECT_LE(heads.front()-due+1000100,aecp_service_limit_ns)<<"the failure within the service bound of its deadline";
    Bytes format=target(5,0,12);put(format,4,get(desc(5).value+74,8),8);
    Bytes info=target(6,0,84);put(info,4,0x20000000,4);put(info,24,4321,4);
    Bytes name=target(0,0,72);put(name,4,1,2);std::fill(name.begin()+8,name.end(),0x5a);
    Bytes rate=target(2,0,8);std::copy_n(desc(2).value+get(desc(2).value+140,2),4,rate.begin()+4);
    Bytes clock=target(36,0,8);put(clock,4,get(desc(36).value+70,2),2);
    Bytes map=target(14,0,16);put(map,4,1,2);put(map,10,1,2);put(map,12,1,2);
    const std::vector<std::pair<unsigned,Bytes>> changes={{1,Bytes(16)},{6,Bytes(4)},{8,format},{14,info},
        {16,name},{20,rate},{22,clock},{24,identify},{44,map},{45,map}};
    for(const auto &[cmd,body]:changes){
        heads.clear();const uint64_t origin=ns;const auto held=far.commits.size();
        receive(cmd,body,AECP_ENTITY_MISBEHAVING);
        EXPECT_EQ(far.commits.size(),held)<<"command "<<cmd<<" writes nothing";
        ASSERT_EQ(heads.size(),1u)<<"command "<<cmd<<": the refusal alone";
        EXPECT_LE(heads.front()-origin+1000100,aecp_service_limit_ns)<<"command "<<cmd<<": within the service bound";
    }
    EXPECT_EQ(adapter.core.identify,0u);
    for(unsigned cmd:{7u,25u,15u,41u})
        receive(cmd,cmd==7?Bytes(4):cmd==25?target(26,0):target(cmd==15?6:5,0));
    EXPECT_EQ(fabric.bus_err,0u)<<"no write meets a held value";
    auto unlocks=[&](uint32_t from){unsigned n=0;
        for(uint32_t k=from;k<fabric.tx_sent;++k){auto f=mbx_model_tx_frame(&fabric,k);
            if(f!=nullptr&&f->bytes[14]==0xfb&&get(f->bytes+36,2)==0x8001)++n;}
        return n;};
    const uint32_t before=fabric.tx_sent;mbx_model_advance_ms(&fabric,60000);service(100);
    EXPECT_FALSE(adapter.core.locked)<<"the lock still expires at sixty seconds";
    EXPECT_EQ(unlocks(before),0u)<<"no unlock notification while LOCK_HELD is held";
    far.ack=true;for(unsigned i=0;i<MBX_N_IF;++i)mbx_model_face_ack(&fabric,i);service();
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_AECP,MBX_F_AECP_LOCK_HELD_LSB,1),0u)<<"LOCK_HELD falls on every interface";
        EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_ENTITY,MBX_F_ENTITY_IDENTIFY_LSB,8),0u)<<"with the IDENTIFY in force";
        EXPECT_FALSE(face.owed[i]);
    }
    EXPECT_EQ(unlocks(before),2u)<<"the expiry, notified to each registered controller once LOCK_HELD is taken";
    EXPECT_EQ(fabric.bus_err,0u)<<"no write meets a held value";
}

// A lock that expires while a change waits is released when the wait ends, at
// most AECP_WAIT_MS late; LOCK_HELD falls before the unlock notification
// (#665; Milan v1.2 5.4.2.2).
TEST_F(Face, ALockThatExpiresWhileAChangeWaitsIsNotifiedOnceTaken)
{
    receive(1,Bytes(16));mbx_model_advance_ms(&fabric,60000-5-25);
    receive(36,{},0,CTLR+1);   // registered late, so no availability probe falls due meanwhile
    far.ack=false;Bytes identify=target(26,0,5);identify[4]=255;receive(24,identify,AECP_IN_PROGRESS);
    mbx_model_advance_ms(&fabric,30);service();
    EXPECT_TRUE(adapter.core.locked)<<"the expiry follows the wait";
    const uint32_t from=fabric.tx_sent;commits.clear();heads.clear();
    far.ack=true;for(unsigned i=0;i<MBX_N_IF;++i)mbx_model_face_ack(&fabric,i);service(100);
    EXPECT_FALSE(adapter.core.locked);EXPECT_EQ(adapter.core.identify,255u);
    std::vector<unsigned> order;
    for(uint32_t k=from;k<fabric.tx_sent;++k){auto f=mbx_model_tx_frame(&fabric,k);order.push_back((unsigned)get(f->bytes+36,2));}
    EXPECT_EQ(order,(std::vector<unsigned>{24u,0x8018u,0x8001u}))<<"the change's response and notification, then the expiry's";
    for(unsigned i=0;i<MBX_N_IF;++i)EXPECT_EQ(at(taken(i),MBX_FACE_REG_F_AECP,MBX_F_AECP_LOCK_HELD_LSB,1),0u);
    ASSERT_GE(heads.size(),3u);ASSERT_FALSE(commits.empty());
    EXPECT_LT(commits.back(),heads.back())<<"LOCK_HELD falls before the unlock notification";
}

// IEEE 1722.1-2021 9.3.2.6: a response leaves within 240 ms of its command, and
// a controller that received IN_PROGRESS waits 120 ms for the next. A change
// the datapath never takes is answered within 120 ms of its IN_PROGRESS and
// 240 ms of its command, the service bound included, on the mailbox's own
// millisecond clock (#665; docs/reference/FR_NFR.md).
TEST_F(Face, AWaitingChangeIsAnsweredWithinTheInProgressCadence)
{
    constexpr uint64_t MS=1000000;   // ns
    far.ack=false;Bytes identify=target(26,0,5);identify[4]=255;
    const uint32_t asked=fabric.now_ms;
    const uint32_t from=fabric.tx_sent;
    auto p=command(24,identify);ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));service();
    ASSERT_EQ(fabric.tx_sent-from,1u)<<"IN_PROGRESS";
    ASSERT_EQ(get(mbx_model_tx_frame(&fabric,from)->bytes+16,2)>>11,AECP_IN_PROGRESS);
    const uint32_t in_progress=mbx_model_tx_frame(&fabric,from)->now_ms;
    for(unsigned n=0;n<240u&&fabric.tx_sent==from+1u;++n){mbx_model_advance_ms(&fabric,1);service();}
    ASSERT_EQ(fabric.tx_sent-from,2u)<<"one final response within 240 ms";
    const auto *last=mbx_model_tx_frame(&fabric,from+1u);
    EXPECT_EQ(get(last->bytes+16,2)>>11,AECP_ENTITY_MISBEHAVING);EXPECT_EQ(get(last->bytes+36,2),24u);
    EXPECT_LE((last->now_ms-in_progress)*MS+aecp_service_limit_ns,120*MS)
        <<"the final response within 120 ms of its IN_PROGRESS, the service bound included";
    EXPECT_LE((last->now_ms-asked)*MS+aecp_service_limit_ns,aecp_response_limit_ns)
        <<"and within 240 ms of its command";
    far.ack=true;for(unsigned i=0;i<MBX_N_IF;++i)mbx_model_face_ack(&fabric,i);service();
}

// Each stream's entry goes to its own interface's block; a setting of the
// entity goes to every interface's.
TEST_F(Face, AStreamsSettingGoesToItsOwnInterface)
{
    Bytes b=target(5,0,12);put(b,4,get(desc(5).defaults+74,8),8);
    auto count=far.commits.size();receive(8,b);
    ASSERT_EQ(far.commits.size()-count,MBX_N_IF)<<"the first persisted change also publishes DYN_DIRTY everywhere";
    count=far.commits.size();receive(8,b);
    EXPECT_EQ(far.commits.size()-count,0u)<<"a repeated identical SET publishes nothing";
    Bytes o=target(6,0,12);put(o,4,get(desc(6).defaults+74,8),8);
    count=far.commits.size();receive(8,o);
    ASSERT_EQ(far.commits.size()-count,1u)<<"one stream, one interface";
    EXPECT_EQ(far.commits.back().first,home(6,0));
    face.ports.changed(&face,AECP_CHANGE_CLOCK,36,1);face.ports.changed(&face,AECP_CHANGE_RATE,2,0);
    face.ports.changed(&face,AECP_CHANGE_FORMAT,7,0);face.ports.changed(&face,AECP_CHANGE_SYSTEM_ID,0,0);
    EXPECT_EQ(far.commits.size()-count,1u)<<"a change no face field carries publishes nothing once dirty";
}

// A stream descriptor too short to name its interface, or naming one the
// build lacks, publishes nothing and has no verdict; a missing or short
// CLOCK_DOMAIN publishes clock source 0.
TEST_F(Face, DamagedDescriptorsAndAnInterfaceTheBuildLacksPublishNothing)
{
    auto &in=desc(5,0);const size_t length=in.length;const uint16_t interface=(uint16_t)get(in.value+126,2);
    face.dirty=true;   // DYN_DIRTY already published: a persisted change alone moves no setting
    auto count=far.commits.size();
    in.length=100;face.ports.changed(&face,AECP_CHANGE_FORMAT,5,0);
    EXPECT_FALSE(face.ports.format(&face,5,0,0))<<"a stream naming no interface has no verdict";
    in.length=length;put(in.value+126,MBX_N_IF,2);face.ports.changed(&face,AECP_CHANGE_FORMAT,5,0);
    EXPECT_FALSE(face.ports.format(&face,5,0,0))<<"a stream on an interface the build lacks has no verdict";
    put(in.value+126,interface,2);
    face.ports.changed(&face,AECP_CHANGE_FORMAT,7,0);face.ports.changed(&face,AECP_CHANGE_LATENCY,5,0x7fff);
    face.ports.changed(&face,AECP_CHANGE_CLOCK,5,0);
    EXPECT_EQ(far.commits.size(),count)<<"none of those publishes";
    auto &clock=desc(36,0);const size_t clock_length=clock.length;
    clock.length=60;face.ports.changed(&face,AECP_CHANGE_IDENTIFY,26,0);
    EXPECT_EQ(at(taken(0),MBX_FACE_REG_F_CLOCK,MBX_F_CLOCK_SOURCE_INDEX_LSB,16),0u)<<"a short CLOCK_DOMAIN";
    // #665: the face's core indexes the model's keys too, so the move rebuilds its index as well
    clock.length=clock_length;rekey([&]{clock.configuration=1;aecp_index(&adapter.core);});
    face.ports.changed(&face,AECP_CHANGE_IDENTIFY,26,0);
    EXPECT_EQ(at(taken(0),MBX_FACE_REG_F_CLOCK,MBX_F_CLOCK_SOURCE_INDEX_LSB,16),0u)<<"no CLOCK_DOMAIN in force";
    rekey([&]{clock.configuration=0;aecp_index(&adapter.core);});
    far.reply=MBX_MODEL_SILENT;
    EXPECT_FALSE(face.ports.format(&face,6,0,get(desc(6).defaults+74,8)))<<"an unanswered verdict refuses";
}

TEST_F(Face, BeforeOpenTheSettingsCarryNoReadyAndAHeldBlockIsOwed)
{
    aecp_face early{};aecp_face_init(&early,&ports);aecp_face_attach(&early,&adapter.core);
    early.ports.changed(&early,AECP_CHANGE_IDENTIFY,26,0);
    EXPECT_EQ(at(taken(0),MBX_FACE_REG_F_CTRL,MBX_F_CTRL_READY_LSB,1),0u)<<"no READY before the face opens";
    aecp_face_status(&early,1,2,false);
    EXPECT_EQ(early.restore,1u);EXPECT_EQ(early.nvm,2u);
    // a commit someone else left waiting: the face owes its interface
    far.ack=false;ASSERT_EQ(mbx_face_commit(0),MBX_STATUS_BAD);EXPECT_FALSE(face.owed[0]);
    EXPECT_FALSE(face.ports.applied(&face))<<"a commit someone else left waiting is not applied";
    face.ports.changed(&face,AECP_CHANGE_IDENTIFY,26,0);EXPECT_TRUE(face.owed[0]);
    far.ack=true;mbx_model_face_ack(&fabric,0);while(aecp_face_poll(&face)){for(unsigned i=0;i<MBX_N_IF;++i)mbx_model_face_ack(&fabric,i);}
    EXPECT_FALSE(face.owed[0]);
    // the store's words alone, or the dirty level alone, publish on every interface
    auto count=far.commits.size();aecp_face_status(&face,face.restore,face.nvm,!face.dirty);
    EXPECT_EQ(far.commits.size()-count,MBX_N_IF);
    count=far.commits.size();aecp_face_status(&face,face.restore,face.nvm+1,face.dirty);
    EXPECT_EQ(far.commits.size()-count,MBX_N_IF);
    count=far.commits.size();aecp_face_status(&face,face.restore,face.nvm,face.dirty);
    EXPECT_EQ(far.commits.size(),count)<<"nothing moved, nothing published";
}

// Before the face opens the saved state is being applied, and the datapath's map store still holds its reset set,
// not the maps the restore applies (aecp_restore_commit moves it after the open's acknowledged publication); its
// verdict's bit 1, every mapped channel kept, reads that set. So a saved format is judged supported alone (bit 0),
// and the restored maps are checked against the restored formats (aecp_restore_settle, #658). From the open on the
// low byte must be exactly 3 again (REQUIREMENTS.md, the persisted inventory; Milan v1.2 5.3.8.1).
TEST_F(Face, BeforeOpenAFormatVerdictJudgesSupportAlone)
{
    aecp_face early{};aecp_face_init(&early,&ports);aecp_face_attach(&early,&adapter.core);
    const uint64_t proposed=get(desc(5).defaults+74,8);
    far.verdict=1;EXPECT_TRUE(early.ports.format(&early,5,0,proposed))<<"supported, before the open";
    far.verdict=0;EXPECT_FALSE(early.ports.format(&early,5,0,proposed))<<"not supported, before the open";
    far.verdict=2;EXPECT_FALSE(early.ports.format(&early,5,0,proposed))<<"kept but not supported, before the open";
    far.verdict=5;EXPECT_FALSE(early.ports.format(&early,5,0,proposed))<<"a bit past 1 in the low byte, before the open";
    far.verdict=0x103;EXPECT_TRUE(early.ports.format(&early,5,0,proposed))<<"the low byte alone, before the open";
    far.verdict=1;EXPECT_FALSE(face.ports.format(&face,5,0,proposed))<<"supported alone refuses once open";
    far.verdict=3;EXPECT_TRUE(face.ports.format(&face,5,0,proposed))<<"3 passes once open";
}

namespace {
struct FaceLatency : Face {};
}

// Every command through the face keeps the original service budget, every
// window read and commit counted at 100 ns an access (aecp/README.md).
TEST_F(FaceLatency, EveryCommandThroughTheFaceKeepsTheServiceBudget)
{
    for(unsigned i=0;i<MBX_N_IF;++i){
        std::vector<std::pair<unsigned,Bytes>> cases={{41,target(5,0)},{41,target(6,0)},{15,target(5,0)},
            {15,target(6,0)},{39,target(9,0)},{8,target(5,0,12)},{8,target(6,0,12)},{14,target(6,0,84)},
            {22,target(36,0,8)},{24,target(26,0,5)},{6,Bytes(4)},{1,Bytes(16)}};
        for(auto &[cmd,b]:cases){
            if(cmd==8)put(b,4,get(desc(get(b,0,2)).defaults+74,8),8);
            if(cmd==14){put(b,4,0x20000000,4);put(b,24,777+i,4);}
            if(cmd==22)put(b,4,get(desc(36).value+70,2),2);
            if(cmd==24)b[4]=(i&1)?0:255;
            heads.clear();const uint64_t origin=ns,first=accesses;receive(cmd,b,0,CTLR,i);
            ASSERT_FALSE(heads.empty())<<cmd;
            const uint64_t elapsed=heads.front()-origin+1000100;
            std::printf("H-AECP-FACE if=%u path=%u elapsed_ns=%llu accesses=%llu\n",MBX_N_IF,cmd,
                        (unsigned long long)elapsed,(unsigned long long)(accesses-first));
            EXPECT_LE(elapsed,aecp_service_limit_ns)<<"the original event service budget, the face included";
        }
    }
    // the worst window path: GET_COUNTERS with every quadlet taking its whole wait bound
    const uint64_t bound=33u*(2u+1u+(MBX_WIN_CTR_WAIT_CYCLES+1u)+1u)+1u;
    std::printf("H-AECP-FACE-COUNTERS-BOUND accesses=%llu elapsed_ns=%llu\n",(unsigned long long)bound,
                (unsigned long long)(bound*100u+1000100u));
    EXPECT_LE(bound*100u+1000100u,aecp_service_limit_ns);
}

#ifdef AECP_TEST_APP
namespace {
struct AppFace : Nvm {
    bool acknowledged=true;   // whether the datapath acknowledges the initial publication
    bool proven=true;         // whether the entity model is proven; if not, the restore ends CLOSED
    mbx_model fabric{};
    Far far{};
    mbx_model_far side{&far,Far::answer,Far::commit};
    aecp_face face{};
    ctrl_app application{};
    ctrl_app_aecp bridge{};
    aecp_mbx adapter{};
    acmp_nvm binding_owner{};
    adp_entity entity{ENTITY,1,MAC,0xc588,2,0x4801,2,0x4801,0};
    acmp_config connection{};
    ctrl_app_config setup{};
    alignas(std::max_align_t) uint8_t arena[SRP_POOL_ARENA_BYTES]{};
    acmp_env acmp_env_ports{};
    uint64_t ns=0;
    std::vector<uint64_t> heads,commits;
    static void trace(void *p,bool write,uint32_t offset,uint32_t) {
        auto &s=*static_cast<AppFace*>(p);s.ns+=100;
        if(write&&offset==MBX_CH_BASE+MBX_CH_AECP*MBX_CH_STRIDE+MBX_CH_REG_TX_HEAD)s.heads.push_back(s.ns);
        if(write&&offset>=MBX_FACE_BASE&&(offset-MBX_FACE_BASE)%MBX_FACE_STRIDE==MBX_FACE_REG_F_COMMIT)
            s.commits.push_back(s.ns);
    }
    void SetUp() override {
        Nvm::SetUp();mbx_model_reset(&fabric);mbx_model_bind(&fabric,nullptr,nullptr);
        far.clock=&ns;mbx_model_far_bind(&fabric,&side);mbx_host_trace(trace,this);
        connection.entity_id=ENTITY;connection.n_interfaces=MBX_N_IF;connection.n_sinks=2;connection.n_sources=2;
        for(unsigned i=0;i<MBX_N_IF;++i){connection.mac[i]=MAC;cfg.mac[i]=MAC;}
        acmp_env_ports={nullptr,[](void*,uint64_t*p){*p=0;return false;},
            [](void*,unsigned,acmp_source_state*p){*p={};},[](void*,unsigned,const acmp_stream*){},
            [](void*,unsigned){},[](void*,unsigned){}};
        setup.entity=&entity;setup.arena=arena;setup.arena_bytes=sizeof arena;
        setup.classes=srp_pool_classes;setup.n_classes=SRP_POOL_N_CLASSES;
        setup.maap_allocation=[](void*,unsigned,uint64_t,uint16_t,bool){};
        setup.acmp=&connection;setup.acmp_env=&acmp_env_ports;
        aecp_face_init(&face,&ports);
        ASSERT_TRUE(ctrl_app_compose(&application,&setup));
        ASSERT_TRUE(ctrl_app_compose_aecp(&application,&bridge,&adapter,&cfg,&face.ports,&owner));
        ASSERT_TRUE(ctrl_app_aecp_attach_face(&bridge,&face));
        EXPECT_FALSE(ctrl_app_aecp_attach_face(&bridge,&face))<<"one face";
        aecp_nvm_init(&owner,&adapter.core,runs,AECP_ENTITY_NAME_RUNS,scratch,AECP_ENTITY_MAP_MAX);
        acmp_nvm_init(&binding_owner,&application.acmp.acmp,NVM_G_BIND,&owner.port);
        if(!proven)owner.port.model_ready=[](void*){return 0;};
        nvm_store_boot(&nvm_fmodel_port,&binding_owner.port);
        ASSERT_TRUE(ctrl_app_open(&application,&setup));
        far.ack=acknowledged;
        ASSERT_EQ(ctrl_app_open_aecp(&bridge),acknowledged&&proven)<<"AECP opens only once the initial publication is acknowledged";
    }
    void TearDown() override {mbx_host_trace(nullptr,nullptr);mbx_model_far_bind(&fabric,nullptr);Nvm::TearDown();}
    void service(unsigned count=20){for(unsigned i=0;i<count;++i)(void)ctrl_loop_service(&application.loop);}
    void aem(unsigned cmd,Bytes body={},uint64_t ctl=CTLR) {
        auto p=command(cmd,body,ctl);ASSERT_TRUE(mbx_model_rx(&fabric,p.data(),p.size(),0));service();
        mbx_model_advance_ms(&fabric,5);
    }
    //! The AECP frames sent from frame `from` on whose command field is cmd.
    unsigned frames(unsigned from,unsigned cmd) {
        unsigned n=0;
        for(unsigned k=from;k<fabric.tx_sent;++k){auto p=mbx_model_tx_frame(&fabric,k);
            if(p!=nullptr&&p->bytes[14]==0xfb&&get(p->bytes+36,2)==cmd)++n;}
        return n;
    }
};
}

// The store's restore and saved-state words reach the datapath, with READY,
// before AECP is released (the ruling, item 4), and again when they move.
TEST_F(AppFace, StoreStatusIsPublishedBeforeAecpOpensAndOnEveryChange)
{
    ASSERT_FALSE(far.commits.empty());
    const auto &b=far.commits.front().second;
    EXPECT_EQ(at(b,MBX_FACE_REG_F_CTRL,MBX_F_CTRL_READY_LSB,1),1u);
    EXPECT_EQ(at(b,MBX_FACE_REG_F_RESTORE,MBX_F_RESTORE_DONE_LSB,1),1u)<<"the boot walk ended";
    EXPECT_EQ(at(b,MBX_FACE_REG_F_RESTORE,MBX_F_RESTORE_BLANK_LSB,1),1u)<<"on a blank store";
    EXPECT_EQ(at(b,MBX_FACE_REG_F_RESTORE,MBX_F_RESTORE_FAIL_LSB,1),0u);
    EXPECT_EQ(at(b,MBX_FACE_REG_F_NVM,MBX_F_NVM_BACKED_LSB,1),1u);
    EXPECT_EQ(at(b,MBX_FACE_REG_F_NVM,MBX_F_NVM_IMG_VALID_LSB,1),1u)<<"the blank image is offered";
    EXPECT_TRUE(heads.empty())<<"no AECP frame before the publication";
    auto count=far.commits.size();
    Bytes f=target(5,0,12);put(f,4,get(desc(5).defaults+74,8),8);aem(8,f);
    EXPECT_GT(far.commits.size(),count);
    EXPECT_EQ(at(far.commits.back().second,MBX_FACE_REG_F_AECP,MBX_F_AECP_DYN_DIRTY_LSB,1),1u);
    for(unsigned n=0;n<200;++n){service(1);nvm_store_service();nvm_fmodel_advance_us(10000);mbx_model_advance_ms(&fabric,10);}
    if(nvm_store_status()->commits_ok>0){
        EXPECT_EQ(at(far.commits.back().second,MBX_FACE_REG_F_AECP,MBX_F_AECP_DYN_DIRTY_LSB,1),0u)
            <<"saved: DYN_DIRTY falls with the store's dirty and pending";
        EXPECT_EQ(at(far.commits.back().second,MBX_FACE_REG_F_NVM,MBX_F_NVM_IMG_VALID_LSB,1),1u);
    }
}

// COUNTERS_CHANGED drives Milan v1.2 Table 5.22's GET_COUNTERS notification,
// at most one per descriptor per second; AVB_INFO_CHANGED and AS_PATH_CHANGED
// drive theirs; a live map write is counted.
TEST_F(AppFace, FaceEventsDriveTheirTable522Notifications)
{
    aem(36);
    unsigned before=fabric.tx_sent;
    mbx_model_face_event(&fabric,0,MBX_MODEL_EV_COUNTERS,6,0);service();
    EXPECT_EQ(frames(before,0x8029),1u)<<"a counter change notifies GET_COUNTERS";
    before=fabric.tx_sent;mbx_model_advance_ms(&fabric,MBX_CTRCHG_HOLDOFF_MS);
    mbx_model_face_event(&fabric,0,MBX_MODEL_EV_COUNTERS,6,0);service();
    mbx_model_advance_ms(&fabric,100);mbx_model_face_event(&fabric,0,MBX_MODEL_EV_COUNTERS,6,0);service();
    EXPECT_LE(frames(before,0x8029),1u)<<"at most one per descriptor per second";
    before=fabric.tx_sent;mbx_model_advance_ms(&fabric,2*MBX_CTRCHG_HOLDOFF_MS);
    mbx_model_face_event(&fabric,0,MBX_MODEL_EV_COUNTERS,0x42,0);service(60);
    EXPECT_GE(frames(before,0x8029),2u)<<"ALL notifies every served descriptor";
    before=fabric.tx_sent;mbx_model_face_event(&fabric,0,MBX_MODEL_EV_AVB,0,0);service();
    EXPECT_EQ(frames(before,0x8027),1u)<<"an AVB_INFO change notifies GET_AVB_INFO";
    before=fabric.tx_sent;mbx_model_face_event(&fabric,0,MBX_MODEL_EV_ASP,0,0);service();
    EXPECT_EQ(frames(before,0x8028),1u)<<"an AS_PATH change notifies GET_AS_PATH";
    mbx_model_face_event(&fabric,0,MBX_MODEL_EV_AMAP,0,0);service();
    EXPECT_EQ(bridge.live_map_writes,1u);
    mbx_event e{};e.type=MBX_EV_TYPE_TIMER;
    for(unsigned n=0;n<application.loop.n_sinks;++n)application.loop.sinks[n].fn(application.loop.sinks[n].ctx,&e);
    EXPECT_EQ(bridge.live_map_writes,1u)<<"another event is not the face's";
}

// AS_PATH_CHANGED (Milan v1.2 Table 5.22; #897): the unsolicited GET_AS_PATH response to the registered controller is
// SUCCESS and carries the sequence the datapath serves as it is built, read through the changed interface's own
// window, and each later change its later sequence.
TEST_F(AppFace, AnAsPathChangeNotifiesTheDatapathsSequence)
{
    aem(36);
    AvbInterface avb(adapter.core);
    for(unsigned i=0;i<MBX_N_IF;++i){
        avb.serve(i);
        for(unsigned n:{2u,3u,0u}){
            std::vector<uint64_t> path;
            for(unsigned k=0;k<n;++k)path.push_back(0x001bc5fffe110000ull|(uint64_t{i}<<12)|(uint64_t{n}<<4)|k);
            far.asp.at(i)=path;far.asked.clear();
            const unsigned before=fabric.tx_sent;
            mbx_model_face_event(&fabric,i,MBX_MODEL_EV_ASP,0,0);service();
            ASSERT_EQ(frames(before,0x8028),1u)<<"an AS_PATH change notifies GET_AS_PATH";
            for(unsigned k=before;k<fabric.tx_sent;++k){
                auto p=mbx_model_tx_frame(&fabric,k);
                if(p==nullptr||p->bytes[14]!=0xfb||get(p->bytes+36,2)!=0x8028)continue;
                EXPECT_EQ(p->bytes[15]&0xfu,1u)<<"an AEM_RESPONSE";
                EXPECT_EQ(get(p->bytes+16,2)>>11,0u)<<"the notice is SUCCESS";
                EXPECT_EQ(get(p->bytes+26,8),CTLR)<<"to the registered controller";
                EXPECT_EQ(get(p->bytes+38,2),i)<<"of the AVB interface that changed";
                EXPECT_EQ(get(p->bytes+40,2),n)<<"the sequence the datapath serves at the notice";
                for(unsigned e=0;e<n;++e)EXPECT_EQ(get(p->bytes+42+8*e,8),path[e])<<"entry "<<e;
            }
            ASSERT_FALSE(far.asked.empty())<<"the notice reads the window";
            for(const auto &q:far.asked)EXPECT_EQ(q[0],i)<<"through the changed interface's window";
        }
    }
}

TEST_F(AppFace, AttachRefusesAFullLoop)
{
    ctrl_app_aecp other{};other.app=&application;other.aecp=&adapter;
    const unsigned saved=application.loop.n_sinks;application.loop.n_sinks=CTRL_LOOP_MAX_SINKS;
    EXPECT_FALSE(ctrl_app_aecp_attach_face(&other,&face))<<"a full loop refuses the face";application.loop.n_sinks=saved;
}
// The store's every terminal and flag, in the processor's CSR bits.
TEST_F(AppFace, StoreWordsCarryEveryTerminalAndFlag)
{
    struct Row{nvm_terminal terminal;uint32_t done,fail,blank,closed,rb;};
    const Row rows[]={{NVM_T_NONE,0,0,0,0,0},{NVM_T_COMPLETE,1,0,0,0,0},{NVM_T_BLANK,1,0,1,0,0},
                      {NVM_T_DEFAULTS,1,1,0,0,1},{NVM_T_CLOSED,0,1,0,1,0}};
    uint32_t restore=0,nvm=0;bool dirty=true;
    for(const Row &r:rows){
        nvm_status s{};s.terminal=r.terminal;
        ctrl_app_aecp_store_words(&s,&restore,&nvm,&dirty);
        EXPECT_EQ((restore>>MBX_F_RESTORE_DONE_LSB)&1u,r.done)<<"terminal "<<r.terminal;
        EXPECT_EQ((restore>>MBX_F_RESTORE_FAIL_LSB)&1u,r.fail)<<"terminal "<<r.terminal;
        EXPECT_EQ((restore>>MBX_F_RESTORE_BLANK_LSB)&1u,r.blank)<<"terminal "<<r.terminal;
        EXPECT_EQ((restore>>MBX_F_RESTORE_CLOSED_LSB)&1u,r.closed)<<"terminal "<<r.terminal;
        EXPECT_EQ((restore>>MBX_F_RESTORE_RB_LSB)&1u,r.rb)<<"terminal "<<r.terminal;
        EXPECT_EQ((restore>>MBX_F_RESTORE_BUSY_LSB)&1u,0u);
        EXPECT_EQ((restore>>MBX_F_RESTORE_RS_CAUSE_LSB)&7u,0u);EXPECT_EQ((restore>>MBX_F_RESTORE_CAUSE_LSB)&3u,0u);
        EXPECT_FALSE(dirty);
    }
    nvm_status bindings{};bindings.terminal=NVM_T_COMPLETE;bindings.bind_terminal=NVM_T_DEFAULTS;
    ctrl_app_aecp_store_words(&bindings,&restore,&nvm,&dirty);
    EXPECT_EQ(restore,(1u<<MBX_F_RESTORE_DONE_LSB)|(1u<<MBX_F_RESTORE_FAIL_LSB))<<"the binding walk's failure is reported";
    nvm_status unread{};unread.terminal=NVM_T_BLANK;unread.unread=2;
    ctrl_app_aecp_store_words(&unread,&restore,&nvm,&dirty);
    EXPECT_EQ(restore,(1u<<MBX_F_RESTORE_DONE_LSB)|(1u<<MBX_F_RESTORE_BLANK_LSB)|(1u<<MBX_F_RESTORE_FAIL_LSB))
        <<"an unread slot may hold the saved state";
    unread.terminal=NVM_T_COMPLETE;ctrl_app_aecp_store_words(&unread,&restore,&nvm,&dirty);
    EXPECT_EQ(restore,1u<<MBX_F_RESTORE_DONE_LSB)<<"the other slot was accepted";

    // F_NVM (docs/design/SAVED_STATE_FASTCONNECT.md 9.1 to 9.3)
    const uint32_t backed=1u<<MBX_F_NVM_BACKED_LSB,alarm=1u<<MBX_F_NVM_ALARM_LSB,open=1u<<MBX_F_NVM_DIRTY_LSB,
                   stale=1u<<MBX_F_NVM_STALE_LSB,pend=1u<<MBX_F_NVM_PEND_LSB,image=1u<<MBX_F_NVM_IMG_VALID_LSB,
                   owed=1u<<MBX_F_NVM_OWED_LSB;
    for(int phase=NVM_P_OFF;phase<=NVM_P_HELD;++phase){
        nvm_status s{};s.terminal=NVM_T_COMPLETE;s.phase=static_cast<nvm_phase>(phase);
        ctrl_app_aecp_store_words(&s,&restore,&nvm,&dirty);
        const bool runs=phase!=NVM_P_OFF&&phase!=NVM_P_HELD;
        EXPECT_EQ(nvm,image|(runs?backed:0u)|(runs&&phase!=NVM_P_IDLE?owed:0u))<<"phase "<<phase;
        s.dirty=1;ctrl_app_aecp_store_words(&s,&restore,&nvm,&dirty);
        EXPECT_EQ(nvm&owed,runs?owed:0u)<<"a change is owed only by a writer that runs, phase "<<phase;
    }
    auto word=[&](int dirty_records,int pending,int failed,unsigned abandoned){
        nvm_status s{};s.terminal=NVM_T_COMPLETE;s.phase=NVM_P_IDLE;
        s.dirty=dirty_records;s.pending=pending;s.stale=failed;s.abandoned=abandoned;s.exhausted=abandoned!=0u&&pending;
        ctrl_app_aecp_store_words(&s,&restore,&nvm,&dirty);
        EXPECT_EQ(dirty,(nvm&open)!=0u);
        return nvm;
    };
    EXPECT_EQ(word(1,0,0,0),image|backed|open|owed)<<"changed, not captured";
    EXPECT_EQ(word(0,1,0,0),image|backed|open|owed)<<"captured, not in a verified slot";
    EXPECT_EQ(word(0,1,1,0),image|backed|open|stale|owed)<<"a failed save with attempts left";
    EXPECT_EQ(word(0,1,1,1),image|alarm|open|stale)<<"abandoned: nothing more is owed";
    EXPECT_EQ(word(1,0,0,1),image|alarm|open|stale|owed)<<"a change after the abandoned one";
    EXPECT_EQ(word(0,0,0,1),image|alarm|stale)<<"a later save does not clear the alarm's loss";
    nvm_status none{};none.terminal=NVM_T_DEFAULTS;none.cause=NVM_C_SHAPE;none.last_verdict=NVM_VD_CRC;
    ctrl_app_aecp_store_words(&none,&restore,&nvm,&dirty);
    EXPECT_EQ(nvm,pend|(uint32_t(NVM_VD_CRC)<<MBX_F_NVM_VERDICT_LSB))<<"no writer: no image, everything pending";
    for(nvm_cause cause:{NVM_C_APPLY,NVM_C_SETTLE,NVM_C_MODEL,NVM_C_STAGE}){
        nvm_status s{};s.terminal=NVM_T_DEFAULTS;s.phase=NVM_P_IDLE;s.cause=cause;
        ctrl_app_aecp_store_words(&s,&restore,&nvm,&dirty);
        EXPECT_EQ(nvm,image|backed)<<"cause "<<cause<<" leaves the writer its image";
    }
}

// A CLOSED restore holds AECP until reset, and the datapath reads why, with
// READY 0.
namespace {
struct AppFaceClosed : AppFace {
    AppFaceClosed(){proven=false;}
};
}
TEST_F(AppFaceClosed, AClosedRestoreIsPublishedAndAecpStaysHeld)
{
    EXPECT_FALSE(adapter.core.open);
    EXPECT_TRUE(heads.empty());
    ASSERT_FALSE(far.commits.empty())<<"the store's status is published";
    unsigned published=0;
    for(const auto &[interface,b]:far.commits){
        published|=1u<<interface;
        EXPECT_EQ(at(b,MBX_FACE_REG_F_CTRL,MBX_F_CTRL_READY_LSB,1),0u)<<"no READY";
        EXPECT_EQ(at(b,MBX_FACE_REG_F_RESTORE,MBX_F_RESTORE_CLOSED_LSB,1),1u);
        EXPECT_EQ(at(b,MBX_FACE_REG_F_RESTORE,MBX_F_RESTORE_FAIL_LSB,1),1u);
        EXPECT_EQ(at(b,MBX_FACE_REG_F_RESTORE,MBX_F_RESTORE_DONE_LSB,1),0u);
        EXPECT_EQ(b[MBX_FACE_REG_F_NVM/4u]&((1u<<MBX_F_NVM_BACKED_LSB)|(1u<<MBX_F_NVM_PEND_LSB)|(1u<<MBX_F_NVM_IMG_VALID_LSB)),
                  1u<<MBX_F_NVM_IMG_VALID_LSB)<<"no writer, nothing pending, and its image beside CLOSED";
    }
    EXPECT_EQ(published,(1u<<MBX_N_IF)-1u)<<"on every interface";
}

// The initial publication not acknowledged: AECP stays closed, its interrupts
// and filters too, and a later open that finds every interface's publication
// acknowledged opens it (#665; Milan v1.2 5.6.1).
namespace {
struct AppFaceUnacknowledged : AppFace {
    AppFaceUnacknowledged(){acknowledged=false;}
};
}
TEST_F(AppFaceUnacknowledged, AecpOpensOnlyOnceTheInitialPublicationIsAcknowledged)
{
    EXPECT_FALSE(adapter.core.open)<<"AECP stays closed while the initial publication is not acknowledged";
    EXPECT_TRUE(heads.empty())<<"and sends nothing";
    for(unsigned i=0;i<MBX_N_IF;++i)EXPECT_TRUE(face.owed[i]);
    EXPECT_FALSE(ctrl_app_open_aecp(&bridge))<<"a second open while the block is held opens nothing";
    EXPECT_FALSE(adapter.core.open);
    far.ack=true;for(unsigned i=0;i<MBX_N_IF;++i)mbx_model_face_ack(&fabric,i);
    ASSERT_TRUE(ctrl_app_open_aecp(&bridge))<<"open once every interface acknowledged the publication";
    EXPECT_TRUE(adapter.core.open);
    for(unsigned i=0;i<MBX_N_IF;++i){
        EXPECT_FALSE(face.owed[i]);
        bool ready=false;
        for(auto it=far.commits.rbegin();it!=far.commits.rend();++it)
            if(it->first==i){ready=at(it->second,MBX_FACE_REG_F_CTRL,MBX_F_CTRL_READY_LSB,1)==1u;break;}
        EXPECT_TRUE(ready)<<"READY published on interface "<<i;
    }
    unsigned before=fabric.tx_sent;aem(36);
    EXPECT_EQ(frames(before,36),1u)<<"AECP answers once open";
}

// A commit the datapath has not taken keeps the loop busy until it is published,
// after the change it carried has failed.
TEST_F(AppFace, AHeldCommitKeepsTheLoopBusy)
{
    far.ack=false;Bytes identify=target(26,0,5);identify[4]=255;aem(24,identify);
    mbx_model_advance_ms(&fabric,AECP_WAIT_MS);service();
    EXPECT_FALSE(adapter.core.waiting)<<"the change failed";
    EXPECT_GT(ctrl_loop_service(&application.loop),0u)<<"an owed commit keeps the loop busy";
    far.ack=true;for(unsigned i=0;i<MBX_N_IF;++i)mbx_model_face_ack(&fabric,i);service();
    EXPECT_FALSE(face.owed[0])<<"published once the datapath takes it";
}
#endif
#endif
