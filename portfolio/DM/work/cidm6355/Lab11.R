#define and choose the dataset: this is the same with Step 2 in RM import wizard
Lab11Data<-read.csv(file.choose(),header=FALSE,sep="\t",quote="",stringsAsFactors =FALSE)
#Check the dimension of your data
dim(Lab11Data)
#Assign column names for your data
colnames(Lab11Data)<-c("type","text")
#Select your first column as your factor
Lab11Data$type<-factor(Lab11Data$type)
#check the structure of your data
str(Lab11Data)
#install and use package tm for text mining
install.packages("tm")
library(tm)
#Load the data as a corpus and rename it
Lab11Doc<-Corpus(VectorSource(Lab11Data$text))
#Inspect the content of the document using inspect(Lab11Doc); too long so not included here
#Data cleaning, remove stopwords,numbers,etc.
Lab11Doc1<-tm_map(Lab11Doc,removePunctuation)
Lab11Doc1<-tm_map(Lab11Doc1,tolower)
Lab11Doc1<-tm_map(Lab11Doc1,removeWords,stopwords(kind="en"))
Lab11Doc1<-tm_map(Lab11Doc1, stripWhitespace)
Lab11Doc1<-tm_map(Lab11Doc1, removeNumbers)
#Build a term-document matrix
Lab11Doc2<-TermDocumentMatrix(Lab11Doc1)
#Find words that occur at least 100 times using findFreqTerms()
findFreqTerms(Lab11Doc2, lowfreq=100)
#analyze the association between frequent terms using findAssocs() function
findAssocs(Lab11Doc2, terms="call",corlimit=0.1)
#generate a matrix
Lab11Matrix<-as.matrix(Lab11Doc2)
#Generate a frequency matrix based on the number frequency of each word
Lab11_freqs = sort(rowSums(Lab11Matrix),decreasing=TRUE)
Lab11DF = data.frame(word=names(Lab11_freqs), freq=Lab11_freqs)
#view the first 20 most frequent terms
head(Lab11DF,20)
#Visualize the first 20 most frequent terms
library(ggplot2)
Lab11DF_top<-Lab11DF[1:20,]
ggplot(Lab11DF_top,aes(x=word,y=freq))+geom_bar(stat="identity") + coord_flip() + labs(title = "Most Frequent Words")
#install and use wordcloud library for visualization
install.packages("wordcloud")
library(wordcloud)
set.seed(123)
#Generate bag of words to show the top 200 words.
wordcloud(word=Lab11DF$word,freq=Lab11DF$freq,max.words=200,random.order=FALSE,colors=brewer.pal(8, "Dark2"))
